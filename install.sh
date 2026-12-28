#!/usr/bin/env bash
# Installation is deliberately limited to a fresh, dedicated Ubuntu 24.04 host.
set -Eeuo pipefail
umask 077
export LANG=C.UTF-8 LC_ALL=C.UTF-8
cd "$(dirname "$(readlink -f "$0")")"
[[ $EUID -eq 0 ]] || { echo "Run with sudo."; exit 1; }
source /etc/os-release
[[ $ID == ubuntu && $VERSION_ID == 24.04 ]] || { echo "Ubuntu 24.04 required."; exit 1; }
SRC=$PWD
source "$SRC/deploy/common.sh"
HOST=""; PORT=8443; WAN=""; CERT=""; KEY=""; SSL_EMAIL=""; LEGACY=0; CONFIRM=0; RESUME=0; PORT_SET=0; FINISH=0
while (($#)); do
 case "$1" in
  --host) HOST="$2"; shift 2;;
  --port) PORT="$2"; PORT_SET=1; shift 2;;
  --wan) WAN="$2"; shift 2;;
  --tls-cert) CERT="$2"; shift 2;;
  --tls-key) KEY="$2"; shift 2;;
  --ssl-email) SSL_EMAIL="$2"; shift 2;;
  --legacy-dh2) LEGACY=1; shift;;
  --fresh-server) CONFIRM=1; shift;;
  --resume) RESUME=1; shift;;
  --finish) FINISH=1; shift;;
  *) echo "Unknown option: $1"; exit 1;;
 esac
done
trap 'echo "Installation stopped at line $LINENO. Inspect journal and /etc/anivpn; do not blindly rerun." >&2' ERR
export DEBIAN_FRONTEND=noninteractive
# Explicitly check each daemon; a SysV-generated xl2tpd unit may be enabled
# without being started by a multi-unit "enable --now" operation.
SERVICES=(anivpn-firewall.service anivpn-agent.service strongswan-starter.service xl2tpd.service anivpn-api.service nginx.service freeradius.service postgresql.service)
show_service_error() {
  local unit="$1"
  printf '\nERROR: %s is not active.\n' "$unit" >&2
  systemctl status "$unit" --no-pager -l >&2 || true
  journalctl -u "$unit" -b -n 25 --no-pager >&2 || true
}
verify_installation() {
  local unit deadline panel
  local missing=()
  deadline=$((SECONDS + 30))
  while :; do
    missing=()
    for unit in "${SERVICES[@]}"; do
      if ! systemctl is-active --quiet "$unit"; then missing+=("$unit"); fi
    done
    if (( ${#missing[@]} == 0 )); then break; fi
    if (( SECONDS >= deadline )); then
      for unit in "${missing[@]}"; do show_service_error "$unit"; done
      echo "Fix the reported service and run install.sh --finish. Do not reinstall." >&2
      return 1
    fi
    sleep 2
  done
  for unit in "${SERVICES[@]}"; do printf '  [OK] %s\n' "$unit"; done
  health_wait || return 1
  touch /etc/anivpn/installation-complete; chmod 600 /etc/anivpn/installation-complete
  printf '\nInstallation finished successfully.\n'
  show_credentials
  echo 'Run anivpn to update, restart, manage SSL, reset credentials or uninstall.'
  echo 'Provider firewall: allow panel TCP port, UDP 500/4500 and ESP; restrict management access as appropriate.'
  echo 'Test a real device before serving customers.'

}
if (( FINISH )); then
  [[ "$RESUME" == 0 && "$CONFIRM" == 0 && "$PORT_SET" == 0 && -z "$HOST" && -z "$WAN" && -z "$CERT" && -z "$KEY" && "$LEGACY" == 0 ]] || { echo "Use --finish by itself." >&2; exit 1; }
  [[ -f /etc/anivpn/initial-credentials && ! -L /etc/anivpn/initial-credentials && "$(stat -c '%u' /etc/anivpn/initial-credentials)" == 0 && -f /etc/systemd/system/anivpn-api.service ]] || {
    echo "No supported Ani VPN installation found." >&2; exit 1;
  }
  printf 'Verifying existing installation without changing configuration...\n'
  verify_installation
  exit 0
fi
if (( ! RESUME )); then
[[ "$HOST" =~ ^[A-Za-z0-9][A-Za-z0-9.-]{0,252}$ && "$PORT" =~ ^[0-9]{2,5}$ && "$PORT" -ge 1024 && "$PORT" -le 65535 ]] || { echo "Usage: sudo bash install.sh --host VPN_IP_OR_DNS --fresh-server [--port 8443]"; exit 1; }
[[ "$CONFIRM" == 1 ]] || { echo "Confirm dedicated fresh host with --fresh-server (VPN/firewall settings will be modified)."; exit 1; }
[[ ! -e /opt/anivpn && ! -e /etc/anivpn ]] || { echo "Existing/partial Ani VPN install: stop and inspect before continuing."; exit 1; }
if [[ -z "$WAN" ]]; then WAN=$(ip -4 route get 1.1.1.1 | awk '{for(i=1;i<=NF;i++) if($i=="dev"){print $(i+1);exit}}'); fi
[[ "$WAN" =~ ^[a-zA-Z0-9_.:-]{1,15}$ && -d /sys/class/net/$WAN ]] || { echo "Invalid WAN interface; use --wan"; exit 1; }
[[ -z "$CERT" && -z "$KEY" || -f "$CERT" && -f "$KEY" ]] || { echo "Provide both TLS certificate and private key."; exit 1; }
for pkg in strongswan-starter xl2tpd freeradius nginx postgresql; do
 if dpkg-query -W -f='${db:Status-Status}' "$pkg" 2>/dev/null | grep -qx installed; then echo "$pkg is installed. Use a fresh dedicated host."; exit 1; fi
done
if ss -H -ltn | awk '{print $4}' | grep -qE ":$PORT$"; then echo "Panel port is already in use"; exit 1; fi
read_account
if [[ -z "$CERT" && -z "$SSL_EMAIL" && "$HOST" == *.* && ! "$HOST" =~ ^[0-9.]+$ ]]; then
  printf 'Trusted HTTPS requires your domain to resolve here and inbound TCP 80 to be reachable.\n'
  read -r -p "Issue a free Let's Encrypt SSL certificate during installation? [y/N]: " want_ssl </dev/tty
  if [[ "${want_ssl,,}" == y || "${want_ssl,,}" == yes ]]; then read -r -p 'Certificate contact email: ' SSL_EMAIL </dev/tty; fi
fi
printf '\n[1/6] Installing system packages...\n' 
apt-get update
apt-get install -y --no-install-recommends postgresql postgresql-client python3-venv python3-pip freeradius freeradius-postgresql freeradius-utils ppp xl2tpd strongswan-starter strongswan-charon libstrongswan-standard-plugins nginx curl openssl kmod iptables ipset iproute2 ca-certificates
systemctl stop xl2tpd strongswan-starter freeradius nginx
modprobe ppp_generic
modprobe l2tp_ppp
modprobe xfrm_user
[[ -c /dev/ppp ]] || { echo "PPP device unavailable: check VPS kernel/provider."; exit 1; }
printf '\n[2/6] Installing the application and Python dependencies...\n'
getent passwd anivpn >/dev/null || useradd --system --home /opt/anivpn --shell /usr/sbin/nologin anivpn
install -d -m 755 /opt/anivpn
cp -a app web deploy requirements.txt /opt/anivpn/
chown -R root:root /opt/anivpn
chmod -R go-w /opt/anivpn
# Source trees must be readable by unprivileged API service (extract permissions may vary).
find /opt/anivpn -type d -exec chmod 755 {} +
find /opt/anivpn/app /opt/anivpn/web -type f -exec chmod 644 {} +
python3 -m venv /opt/anivpn/venv
/opt/anivpn/venv/bin/pip install --disable-pip-version-check -r /opt/anivpn/requirements.txt
chmod -R a+rX /opt/anivpn/venv
install -d -m 750 -o root -g anivpn /etc/anivpn
install -d -m 750 -o root -g anivpn /etc/anivpn/certs
openssl rand -base64 32 | tr -- '+/' '-_' > /etc/anivpn/portal.key
chown root:anivpn /etc/anivpn/portal.key; chmod 640 /etc/anivpn/portal.key
DBPASS=$(openssl rand -hex 32); RADIUSPW=$(openssl rand -hex 32); SECRET=$(openssl rand -hex 24); PSK=$(openssl rand -hex 24)
cat > /etc/anivpn/app.env <<ENV
DATABASE_URL=postgresql://anivpn:$DBPASS@127.0.0.1/anivpn
VPN_HOST=$HOST
VPN_PSK=$PSK
VPN_POOL=10.77.0.0/24
VPN_DNS=1.1.1.1,9.9.9.9
VPN_WAN=$WAN
ENV
chown root:anivpn /etc/anivpn/app.env; chmod 640 /etc/anivpn/app.env
cat > /etc/anivpn/gateway.env <<ENV
VPN_WAN=$WAN
VPN_POOL=10.77.0.0/24
ENV
chmod 600 /etc/anivpn/gateway.env
printf '\n[3/6] Configuring PostgreSQL and generating initial credentials...\n'
systemctl enable --now postgresql
runuser -u postgres -- psql -v ON_ERROR_STOP=1 <<SQL
CREATE ROLE anivpn LOGIN PASSWORD '$DBPASS';
CREATE ROLE anivpn_radius LOGIN PASSWORD '$RADIUSPW';
CREATE DATABASE anivpn OWNER anivpn;
REVOKE ALL ON DATABASE anivpn FROM PUBLIC;
GRANT CONNECT ON DATABASE anivpn TO anivpn_radius;
SQL
PGPASSWORD="$DBPASS" psql -h 127.0.0.1 -U anivpn -d anivpn -v ON_ERROR_STOP=1 -f /opt/anivpn/app/schema.sql
PGPASSWORD="$DBPASS" psql -h 127.0.0.1 -U anivpn -d anivpn -v ON_ERROR_STOP=1 -f /opt/anivpn/app/migrate.sql
runuser -u postgres -- psql -d anivpn -v ON_ERROR_STOP=1 <<SQL
GRANT USAGE ON SCHEMA public TO anivpn_radius;
GRANT SELECT ON radcheck,radreply,radgroupcheck,radgroupreply,radusergroup TO anivpn_radius;
SQL
set -a; source /etc/anivpn/app.env; set +a
cd /opt/anivpn
printf '%s\n%s\n' "$ADMIN_USER" "$ADMIN_PASSWORD" | runuser -u anivpn -- /opt/anivpn/venv/bin/python -m app.bootstrap create
printf 'Panel: https://%s:%s\nUsername: %s\nPassword: %s\nVPN PSK: %s\n' "$HOST" "$PORT" "$ADMIN_USER" "$ADMIN_PASSWORD" "$PSK" > /etc/anivpn/initial-credentials
unset ADMIN_PASSWORD
chmod 600 /etc/anivpn/initial-credentials

printf '\n[4/6] Configuring FreeRADIUS, PPP, and IPsec...\n'
# Local RADIUS server. The database role can only SELECT the authentication views.
R=/etc/freeradius/3.0
[[ -d $R/mods-config/sql/main/postgresql ]] || { echo "FreeRADIUS config layout differs; review manually."; exit 1; }
cp -a "$R" /etc/anivpn/freeradius-original
# Replace stock config's SQL driver and connection fields. Preserve packaged queries.
python3 - "$R" "$RADIUSPW" <<'PY'
import re,sys,pathlib
root,pw=sys.argv[1:]; p=pathlib.Path(root)/'mods-available/sql'; s=p.read_text()
def setfield(k,v):
 global s
 pattern=r'^([ \t]*)#?[ \t]*'+re.escape(k)+r'\s*=.*$'
 s,n=re.subn(pattern,lambda m:m.group(1)+k+' = '+v,s,count=1,flags=re.M)
 if not n:
  s=s.replace('sql {','sql {\n    '+k+' = '+v,1)
for k,v in [('dialect','"postgresql"'),('driver','"rlm_sql_postgresql"'),('server','"127.0.0.1"'),('port','5432'),('login','"anivpn_radius"'),('password','"'+pw+'"'),('radius_db','"anivpn"'),('read_clients','no'),('read_groups','no'),('read_profiles','no')]:
 setfield(k,v)
p.write_text(s)
PY
chown root:freerad "$R/mods-available/sql"; chmod 640 "$R/mods-available/sql"
ln -sf ../mods-available/sql "$R/mods-enabled/sql"
# Restrict listeners to loopback; no public RADIUS ports.
rm -f "$R/sites-enabled/default" "$R/sites-enabled/inner-tunnel"
cat > "$R/clients.conf" <<CONF
client anivpn_local {
 ipaddr = 127.0.0.1
 secret = $SECRET
 # PPP radiusclient is loopback-only; older plugin may not send Message-Authenticator.
 require_message_authenticator = no
}
CONF
cat > "$R/sites-available/anivpn" <<'CONF'
server anivpn {
 listen {
  type = auth
  ipaddr = 127.0.0.1
  port = 1812
 }
 listen {
  type = acct
  ipaddr = 127.0.0.1
  port = 1813
 }
 authorize {
  mschap
  sql
  if (notfound || fail || invalid || reject) {
   reject
  }
  if (!&control:NT-Password) {
   reject
  }
 }
 authenticate {
  Auth-Type MS-CHAP {
   mschap
  }
 }
 accounting {
  detail
  ok
 }
}
CONF
ln -s ../sites-available/anivpn "$R/sites-enabled/anivpn"
chown root:freerad "$R/clients.conf" "$R/sites-available/anivpn"; chmod 640 "$R/clients.conf" "$R/sites-available/anivpn"
else
# Resume only an interrupted dedicated Ani VPN install whose database and RADIUS
# configuration already exist. Never regenerate credentials or overwrite the database.
printf '\n[Resume] Checking the existing Ani VPN installation...\n'
[[ -z "$HOST" && -z "$WAN" && "$PORT_SET" == 0 && "$CONFIRM" == 0 ]] || {
  echo "Resume uses the existing host, port and network settings; do not pass --host, --port, --wan or --fresh-server." >&2; exit 1;
}
[[ -z "$CERT" && -z "$KEY" || -f "$CERT" && -f "$KEY" ]] || { echo "Provide both TLS certificate and private key." >&2; exit 1; }
R=/etc/freeradius/3.0
if [[ -f /etc/anivpn/installation-complete ]] || systemctl is-active --quiet anivpn-api || systemctl is-active --quiet anivpn-agent; then
  echo "Ani VPN is already installed or services are running. Do not use the interrupted-install recovery mode." >&2; exit 1
fi
for file in /etc/anivpn/app.env /etc/anivpn/gateway.env /etc/anivpn/initial-credentials "$R/clients.conf" "$R/sites-available/anivpn"; do
  [[ -f "$file" && ! -L "$file" && "$(stat -c '%u' "$file")" == 0 ]] || { echo "Resume preflight failed: missing or unexpected $file" >&2; exit 1; }
done
[[ -d /etc/anivpn/freeradius-original && -x /opt/anivpn/venv/bin/python && -f /opt/anivpn/deploy/radius-dictionary && -L "$R/sites-enabled/anivpn" ]] || {
  echo "The installation did not reach the supported FreeRADIUS recovery checkpoint." >&2; exit 1;
}
grep -Fq 'server anivpn {' "$R/sites-available/anivpn" || { echo "Unexpected RADIUS server configuration." >&2; exit 1; }
grep -Fq 'client anivpn_local {' "$R/clients.conf" || { echo "Unexpected RADIUS client configuration." >&2; exit 1; }
set -a; source /etc/anivpn/app.env; set +a
HOST="${VPN_HOST:-}"; WAN="${VPN_WAN:-}"; PSK="${VPN_PSK:-}"
PORT=$(awk '/^Panel: https:\/\// {n=split($2,a,":"); print a[n]; exit}' /etc/anivpn/initial-credentials)
SECRET=$(awk '$1=="secret" && $2=="=" {print $3; exit}' "$R/clients.conf")
[[ "$HOST" =~ ^[A-Za-z0-9][A-Za-z0-9.-]{0,252}$ && "$PORT" =~ ^[0-9]{2,5}$ && "$PORT" -ge 1024 && "$PORT" -le 65535 && "$WAN" =~ ^[a-zA-Z0-9_.:-]{1,15}$ && -d /sys/class/net/$WAN && "$PSK" =~ ^[0-9a-f]{48}$ && "$SECRET" =~ ^[0-9a-f]{48}([0-9a-f]{16})?$ && -n "${DATABASE_URL:-}" ]] || {
  echo "Existing configuration could not be validated. No credentials were changed." >&2; exit 1;
}
cd /opt/anivpn
runuser -u anivpn -- /opt/anivpn/venv/bin/python -c 'from app.db import connect; c=connect(); c.execute("SELECT 1 FROM vpn_users LIMIT 1"); c.close()'
printf 'Existing database verified; preserving user and admin credentials.\n'
cp -a "$SRC/app/." /opt/anivpn/app/
cp -a "$SRC/web/." /opt/anivpn/web/
cp -a "$SRC/deploy/." /opt/anivpn/deploy/
cp -a "$SRC/requirements.txt" /opt/anivpn/requirements.txt
find /opt/anivpn/app /opt/anivpn/web /opt/anivpn/deploy -type d -exec chmod 755 {} +
find /opt/anivpn/app /opt/anivpn/web -type f -exec chmod 644 {} +
/opt/anivpn/venv/bin/pip install --disable-pip-version-check -r /opt/anivpn/requirements.txt
migrate_db

# The bundled radiusclient in Ubuntu 24.04 ppp 2.4.9 supports at most 48 bytes.
# A partially installed older release may have generated a 64-character secret.
if (( ${#SECRET} > 48 )); then
  cp -a "$R/clients.conf" /etc/anivpn/radius-clients-before-ppp-fix.conf
  SECRET=${SECRET:0:48}
  sed -i -E "s/^([[:space:]]*secret[[:space:]]*=[[:space:]]*)[0-9a-f]{64}$/\1$SECRET/" "$R/clients.conf"
  [[ $(awk '$1=="secret" && $2=="=" {print $3; exit}' "$R/clients.conf") == "$SECRET" ]]
  printf 'Adjusted loopback RADIUS client secret for PPP compatibility.\n'
fi
fi
# The dedicated server uses MS-CHAPv2, not EAP. Stock EAP requires a virtual
# server with Auth-Type EAP; leaving its enabled symlink causes instantiation to fail.
if [[ -L "$R/mods-enabled/eap" || -f "$R/mods-enabled/eap" ]]; then
  install -d -m 700 /etc/anivpn/freeradius-disabled
  if [[ -e /etc/anivpn/freeradius-disabled/eap || -L /etc/anivpn/freeradius-disabled/eap ]]; then
    echo "An EAP module backup already exists; inspect before replacing it." >&2; exit 1
  fi
  mv -- "$R/mods-enabled/eap" /etc/anivpn/freeradius-disabled/eap
  printf 'Disabled unused EAP module; preserved its previous entry.\n'
elif [[ -e "$R/mods-enabled/eap" ]]; then
  echo "Unexpected EAP module entry. Inspect it manually." >&2; exit 1
fi
printf 'Checking FreeRADIUS configuration (MS-CHAPv2 only)...\n'
freeradius -XC
systemctl enable freeradius
systemctl restart freeradius

# PPP Radius plugin shipped by Ubuntu ppp.
RC=/etc/anivpn/radiusclient
install -d -m 700 "$RC"
find /usr/lib/pppd -name radius.so -print -quit | grep -q radius.so
install -m 600 /opt/anivpn/deploy/radius-dictionary "$RC/dictionary"
cat > "$RC/radiusclient.conf" <<CONF
auth_order radius
login_tries 4
login_timeout 60
nologin /etc/nologin
issue /etc/issue
authserver 127.0.0.1:1812
acctserver 127.0.0.1:1813
dictionary $RC/dictionary
servers $RC/servers
seqfile /run/anivpn-radius.seq
mapfile /dev/null
login_radius /bin/false
login_local /bin/false
radius_timeout 3
radius_retries 2
CONF
printf '127.0.0.1\t%s\n' "$SECRET" > "$RC/servers"; chmod 600 "$RC/servers"
[[ -e /etc/anivpn/ipsec.conf.original ]] || cp -a /etc/ipsec.conf /etc/anivpn/ipsec.conf.original
[[ -e /etc/anivpn/ipsec.secrets.original ]] || cp -a /etc/ipsec.secrets /etc/anivpn/ipsec.secrets.original
[[ -e /etc/anivpn/xl2tpd.conf.original ]] || cp -a /etc/xl2tpd/xl2tpd.conf /etc/anivpn/xl2tpd.conf.original
IKE='aes256-sha256-modp2048,aes128-sha256-modp2048,aes256-sha1-modp2048,aes128-sha1-modp2048'
[[ "$LEGACY" == 1 ]] && IKE+=',aes256-sha1-modp1024,aes128-sha1-modp1024'
cat > /etc/ipsec.conf <<CONF
config setup
    uniqueids=no
conn anivpn-l2tp
    keyexchange=ikev1
    type=transport
    authby=psk
    left=%defaultroute
    leftprotoport=17/1701
    right=%any
    rightprotoport=17/%any
    ike=$IKE!
    esp=aes256-sha256,aes128-sha256,aes256-sha1,aes128-sha1!
    rekey=no
    dpddelay=30s
    dpdaction=clear
    auto=add
CONF
printf '%%any %%any : PSK "%s"\n' "$PSK" > /etc/ipsec.secrets; chmod 600 /etc/ipsec.secrets
cat > /etc/xl2tpd/xl2tpd.conf <<'CONF'
[global]
port = 1701
[lns default]
ip range = 10.77.0.10-10.77.0.250
local ip = 10.77.0.1
require authentication = yes
; Do not pass require-chap (MD5) to pppd. PPP requires MS-CHAPv2 below.
require chap = no
refuse pap = yes
name = AniVPN
pppoptfile = /etc/ppp/options.anivpn
length bit = yes
pass peer = yes
CONF
cat > /etc/ppp/options.anivpn <<'CONF'
auth
require-mschap-v2
refuse-pap
refuse-chap
refuse-mschap
refuse-eap
noccp
noipv6
nodefaultroute
mtu 1380
mru 1380
ms-dns 1.1.1.1
ms-dns 9.9.9.9
lcp-echo-interval 20
lcp-echo-failure 3
plugin radius.so
radius-config-file /etc/anivpn/radiusclient/radiusclient.conf
CONF
for hook in up down; do
 cat > "/etc/ppp/ip-$hook.d/90-anivpn" <<CONF
#!/bin/sh
set -a
. /etc/anivpn/app.env
set +a
cd /opt/anivpn
exec /opt/anivpn/venv/bin/python -m app.agent $hook "\$@"
CONF
 chmod 755 "/etc/ppp/ip-$hook.d/90-anivpn"
done
cat > /etc/sysctl.d/90-anivpn.conf <<'CONF'
net.ipv4.ip_forward=1
CONF
sysctl -p /etc/sysctl.d/90-anivpn.conf

cat > /etc/systemd/system/anivpn-firewall.service <<'CONF'
[Unit]
Description=Ani VPN gateway firewall
After=network-online.target
Wants=network-online.target
Before=xl2tpd.service
[Service]
Type=oneshot
ExecStart=/bin/bash /opt/anivpn/deploy/firewall.sh
RemainAfterExit=yes
[Install]
WantedBy=multi-user.target
CONF
cat > /etc/systemd/system/anivpn-agent.service <<'CONF'
[Unit]
Description=Ani VPN quota and session monitor
After=postgresql.service anivpn-firewall.service
Requires=anivpn-firewall.service
[Service]
Type=simple
WorkingDirectory=/opt/anivpn
EnvironmentFile=/etc/anivpn/app.env
ExecStart=/opt/anivpn/venv/bin/python -m app.agent daemon
Restart=always
RestartSec=3
[Install]
WantedBy=multi-user.target
CONF
install -d /etc/systemd/system/xl2tpd.service.d
cat > /etc/systemd/system/xl2tpd.service.d/anivpn.conf <<'CONF'
[Unit]
Requires=anivpn-firewall.service anivpn-agent.service
After=anivpn-firewall.service anivpn-agent.service
CONF
cat > /etc/systemd/system/anivpn-api.service <<'CONF'
[Unit]
Description=Ani VPN management API
After=postgresql.service
[Service]
User=anivpn
Group=anivpn
WorkingDirectory=/opt/anivpn
EnvironmentFile=/etc/anivpn/app.env
ExecStart=/opt/anivpn/venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8890 --proxy-headers --forwarded-allow-ips=127.0.0.1
Restart=on-failure
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true
[Install]
WantedBy=multi-user.target
CONF
cat > /etc/systemd/system/anivpn-backup.service <<'CONF'
[Unit]
Description=Ani VPN database backup
[Service]
Type=oneshot
ExecStart=/bin/bash /opt/anivpn/deploy/backup.sh
CONF
cat > /etc/systemd/system/anivpn-backup.timer <<'CONF'
[Unit]
Description=Daily Ani VPN database backup
[Timer]
OnCalendar=daily
Persistent=true
RandomizedDelaySec=15m
[Install]
WantedBy=timers.target
CONF
printf '\n[5/6] Configuring HTTPS, firewall, and system services...\n'
# HTTPS: supply trusted certificate in production; default is self-signed for setup.
if [[ -n "$CERT" ]]; then install -m 644 "$CERT" /etc/anivpn/panel.crt; install -m 600 "$KEY" /etc/anivpn/panel.key
else
 SAN="DNS:$HOST"; [[ "$HOST" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]] && SAN="IP:$HOST"
 openssl req -x509 -newkey rsa:3072 -sha256 -nodes -days 90 -subj "/CN=$HOST" -addext "subjectAltName=$SAN" -keyout /etc/anivpn/panel.key -out /etc/anivpn/panel.crt
fi
rm -f /etc/nginx/sites-enabled/default
cat > /etc/nginx/conf.d/anivpn.conf <<CONF
limit_req_zone \$binary_remote_addr zone=ani_login:10m rate=5r/m;
limit_req_zone \$binary_remote_addr zone=ani_customer:10m rate=30r/m;
server {
 listen $PORT ssl;
 server_name $HOST;
 ssl_certificate /etc/anivpn/panel.crt;
 ssl_certificate_key /etc/anivpn/panel.key;
 ssl_protocols TLSv1.2 TLSv1.3;
 client_max_body_size 128k;
 location = /api/login {
  limit_req zone=ani_login burst=8 nodelay;
  limit_req_status 429;
  proxy_pass http://127.0.0.1:8890;
  proxy_set_header Host \$host;
  proxy_set_header X-Forwarded-Proto https;
  proxy_set_header X-Forwarded-For \$remote_addr;
 }
 location = /api/public/customer {
  limit_req zone=ani_customer burst=15 nodelay;
  limit_req_status 429;
  access_log off;
  proxy_pass http://127.0.0.1:8890;
  proxy_set_header Host \$host;
  proxy_set_header X-Forwarded-Proto https;
  proxy_set_header X-Forwarded-For \$remote_addr;
 }
 location / {
  proxy_pass http://127.0.0.1:8890;
  proxy_set_header Host \$host;
  proxy_set_header X-Forwarded-Proto https;
  proxy_set_header X-Forwarded-For \$remote_addr;
 }
}
CONF
printf '\n[6/6] Starting services and checking API health...\n'
nginx -t
systemctl daemon-reload
# Enable on boot first, then explicitly start every unit (including SysV xl2tpd).
systemctl enable anivpn-firewall.service anivpn-agent.service strongswan-starter.service xl2tpd.service anivpn-api.service anivpn-backup.timer nginx.service
for unit in anivpn-firewall.service anivpn-agent.service strongswan-starter.service xl2tpd.service anivpn-api.service anivpn-backup.timer nginx.service; do
  printf 'Starting %s...\n' "$unit"
  if ! systemctl start "$unit"; then show_service_error "$unit"; exit 1; fi
done
install_runtime
if [[ -n "$SSL_EMAIL" ]]; then
  if ssl_issue "$SSL_EMAIL"; then echo "Trusted SSL configured."
  else echo "WARNING: SSL issuance failed. Existing HTTPS certificate remains active; run anivpn to retry." >&2; fi
fi
verify_installation
