#!/usr/bin/env bash
# Repair earlier Ani VPN installations on Ubuntu 24.04 in place.
set -Eeuo pipefail
umask 077
export LANG=C.UTF-8 LC_ALL=C.UTF-8
[[ $EUID -eq 0 ]] || { echo "Run with sudo." >&2; exit 1; }
source /etc/os-release
[[ $ID == ubuntu && $VERSION_ID == 24.04 ]] || { echo "Ubuntu 24.04 required." >&2; exit 1; }
[[ -f /etc/anivpn/app.env && -f /etc/systemd/system/anivpn-api.service ]] || {
  echo "No supported Ani VPN installation found." >&2; exit 1;
}
PPP=/etc/ppp/options.anivpn
CLIENTS=/etc/freeradius/3.0/clients.conf
SERVERS=/etc/anivpn/radiusclient/servers
L2TP=/etc/xl2tpd/xl2tpd.conf
for file in "$PPP" "$CLIENTS" "$SERVERS" "$L2TP"; do
  [[ -f "$file" && ! -L "$file" && "$(stat -c '%u' "$file")" == 0 ]] || {
    echo "Missing or unexpected configuration: $file" >&2; exit 1;
  }
done
for unit in freeradius.service xl2tpd.service; do
  systemctl is-active --quiet "$unit" || { echo "$unit is not active. Start or diagnose it first." >&2; exit 1; }
done
backup=$(mktemp -d /etc/anivpn/ppp-fix.XXXXXXXX)
cp -a "$PPP" "$backup/options.anivpn"
cp -a "$CLIENTS" "$backup/clients.conf"
cp -a "$SERVERS" "$backup/servers"
cp -a "$L2TP" "$backup/xl2tpd.conf"
# Roll back only if the repair fails; existing VPN credentials are never touched.
radius_restarted=0
l2tp_restarted=0
rollback() {
  local status=$?
  trap - EXIT
  if (( status != 0 )); then
    echo "Repair failed. Restoring saved configuration from $backup." >&2
    cp -a "$backup/options.anivpn" "$PPP" || true
    cp -a "$backup/clients.conf" "$CLIENTS" || true
    cp -a "$backup/servers" "$SERVERS" || true
    cp -a "$backup/xl2tpd.conf" "$L2TP" || true
    if (( radius_restarted )); then
      systemctl restart freeradius.service || echo "FreeRADIUS restart failed; inspect journal." >&2
    fi
    if (( l2tp_restarted )); then
      systemctl restart xl2tpd.service || echo "xl2tpd restart failed; inspect journal." >&2
    fi
    echo "Review the backup directory and service logs before retrying." >&2
  fi
  exit "$status"
}
trap rollback EXIT
echo "[1/3] Checking and repairing L2TP/PPP/RADIUS configuration..."
changes=$(python3 - "$PPP" "$CLIENTS" "$SERVERS" "$L2TP" <<'PY'
import re
import sys
from pathlib import Path

ppp, clients, servers, l2tp = map(Path, sys.argv[1:])
ppp_text, clients_text, servers_text, l2tp_text = (
    path.read_text() for path in (ppp, clients, servers, l2tp)
)
if not re.search(r'(?m)^\s*plugin[ \t]+radius\.so[ \t]*$', ppp_text):
    sys.exit("Unexpected PPP configuration; refusing to change it.")
if not re.search(r'(?m)^[ \t]*require-mschap-v2[ \t]*$', ppp_text):
    sys.exit("PPP is not configured to require MS-CHAPv2.")
# Check the expected dedicated Ani VPN LNS before changing its auth selection.
if not re.search(r'(?m)^[ \t]*pppoptfile[ \t]*=[ \t]*/etc/ppp/options\.anivpn[ \t]*$', l2tp_text):
    sys.exit("Unexpected L2TP PPP options path.")
if not re.search(r'(?mi)^[ \t]*require[ \t]+authentication[ \t]*=[ \t]*yes[ \t]*$', l2tp_text):
    sys.exit("L2TP peer authentication is not enabled.")
chap = re.compile(r'(?mi)^([ \t]*require[ \t]+chap[ \t]*=[ \t]*)(yes|no)([ \t]*)$')
if len(list(chap.finditer(l2tp_text))) != 1:
    sys.exit("Unexpected L2TP CHAP configuration; refusing to change it.")
# xl2tpd translates 'require chap = yes' into pppd require-chap.
# pppd 2.4.9 prefers MD5 over MS-CHAPv2 when both are requested.
# Setting this to no removes the MD5 requirement without allowing no-auth.
fixed_l2tp = chap.sub(lambda m: m[1]+'no'+m[3], l2tp_text)
if not re.search(r'(?m)^[ \t]*client[ \t]+anivpn_local[ \t]*\{[ \t]*$', clients_text):
    sys.exit("Unexpected RADIUS client configuration.")
if not re.search(r'(?m)^[ \t]*ipaddr[ \t]*=[ \t]*127\.0\.0\.1[ \t]*$', clients_text):
    sys.exit("RADIUS client is not loopback-only.")
client_pattern = re.compile(r'(?m)^([ \t]*secret[ \t]*=[ \t]*)([0-9a-f]{48}(?:[0-9a-f]{16})?)([ \t]*)$')
server_pattern = re.compile(r'(?m)^([ \t]*127\.0\.0\.1[ \t]+)([0-9a-f]{48}(?:[0-9a-f]{16})?)([ \t]*)$')
cm, sm = list(client_pattern.finditer(clients_text)), list(server_pattern.finditer(servers_text))
if len(cm) != 1 or len(sm) != 1 or cm[0][2] != sm[0][2]:
    sys.exit("Unexpected or inconsistent local RADIUS secrets. No automatic changes.")
old_secret = cm[0][2]
# Ubuntu 24.04's ppp 2.4.9 radiusclient truncates secrets longer than 48 bytes.
# Preserve the first 48 random hex characters (192 bits of entropy).
secret = old_secret[:48]
if secret != old_secret:
    clients.write_text(client_pattern.sub(lambda m: m[1]+secret+m[3], clients_text))
    servers.write_text(server_pattern.sub(lambda m: m[1]+secret+m[3], servers_text))
# The pppol2tp channel does not have the serial-device 'lock' option.
fixed = re.sub(r'(?m)^[ \t]*lock[ \t]*(?:#.*)?(?:\n|$)', '', ppp_text)
if fixed != ppp_text:
    ppp.write_text(fixed)
if fixed_l2tp != l2tp_text:
    l2tp.write_text(fixed_l2tp)
print(int(secret != old_secret), int(fixed_l2tp != l2tp_text))
PY
)
read -r radius_changed l2tp_changed <<< "$changes"
echo "[2/3] Validating FreeRADIUS configuration..."
if ! freeradius -XC >"$backup/radius-check.log" 2>&1; then
  echo "Configuration check failed. See $backup/radius-check.log" >&2
  exit 1
fi
if [[ "$radius_changed" == 1 ]]; then
  echo "Restarting local FreeRADIUS with the compatible shared secret..."
  radius_restarted=1
  systemctl restart freeradius.service
fi
if [[ "$l2tp_changed" == 1 ]]; then
  echo "Restarting xl2tpd to use MS-CHAPv2 only (active L2TP sessions may be disconnected)..."
  l2tp_restarted=1
  systemctl restart xl2tpd.service
fi
echo "[3/3] Checking services..."
systemctl is-active --quiet freeradius.service
systemctl is-active --quiet xl2tpd.service
echo "PPP repair completed. New VPN connections will request MS-CHAPv2."
echo "Configuration backup: $backup"
echo "Reconnect the VPN client. No reinstall, user/password or IPsec PSK change is needed."
