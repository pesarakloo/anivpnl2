#!/usr/bin/env bash
# Upgrade an installed Ani VPN in place. Never rerun the fresh-server installer.
set -Eeuo pipefail
umask 077
export LANG=C.UTF-8 LC_ALL=C.UTF-8
[[ $EUID -eq 0 ]] || { echo "Run with sudo."; exit 1; }
source /etc/os-release
[[ $ID == ubuntu && $VERSION_ID == 24.04 ]] || { echo "Ubuntu 24.04 required."; exit 1; }
cd "$(dirname "$(readlink -f "$0")")"
src=$PWD
[[ -f /etc/anivpn/app.env && -f /etc/systemd/system/anivpn-api.service && -x /opt/anivpn/venv/bin/python ]] || { echo "Existing Ani VPN required."; exit 1; }
source "$src/deploy/common.sh"
read_config
exec 8>/run/anivpn-upgrade.lock
flock -n 8 || { echo "Upgrade already running."; exit 1; }
backup=$(mktemp -d /root/anivpn-upgrade.XXXXXXXX)
echo "Backing up the existing database and application to $backup..."
runuser -u postgres -- pg_dump --format=custom anivpn > "$backup/database.dump"
pg_restore --list "$backup/database.dump" >/dev/null
cp -a "$ETC" "$backup/config"
cp -a /etc/nginx/conf.d/anivpn.conf "$backup/nginx.conf"
cp -a "$ANI/app" "$ANI/web" "$ANI/deploy" "$ANI/requirements.txt" "$backup/"
[[ ! -e /usr/local/sbin/anivpn ]] || cp -a /usr/local/sbin/anivpn "$backup/anivpn-cli"
"$ANI/venv/bin/pip" install --disable-pip-version-check -r "$src/requirements.txt"
rollback(){
  local status=$?
  trap - EXIT
  if (( status!=0 )); then
    echo "Upgrade failed. Restoring previous application files (additive DB columns are retained)." >&2
    systemctl stop anivpn-tls.timer anivpn-api.service || true
    for part in app web deploy; do rm -rf "$ANI/$part"; cp -a "$backup/$part" "$ANI/"; done
    cp -a "$backup/requirements.txt" "$ANI/"
    if [[ -f "$backup/anivpn-cli" ]]; then cp -a "$backup/anivpn-cli" /usr/local/sbin/anivpn; else rm -f /usr/local/sbin/anivpn; fi
    cp -a "$backup/nginx.conf" /etc/nginx/conf.d/anivpn.conf
    nginx -t && systemctl reload nginx.service || true
    systemctl start anivpn-api.service || true
    echo "Original backup: $backup" >&2
  fi
  exit "$status"
}
trap rollback EXIT
systemctl stop anivpn-tls.timer 2>/dev/null || true
systemctl stop anivpn-api.service
for part in app web deploy; do
  rm -rf "$ANI/$part"
  cp -a "$src/$part" "$ANI/"
done
cp -a "$src/requirements.txt" "$ANI/"
chown -R root:root "$ANI/app" "$ANI/web" "$ANI/deploy" "$ANI/requirements.txt"
chmod -R go-w "$ANI/app" "$ANI/web" "$ANI/deploy"
find "$ANI/app" "$ANI/web" "$ANI/deploy" -type d -exec chmod 755 {} +
find "$ANI/app" "$ANI/web" -type f -exec chmod 644 {} +
migrate_db
python3 "$ANI/deploy/nginx-upgrade.py"
install_runtime
systemctl start anivpn-api.service
health_wait
trap - EXIT
echo "Upgrade completed. All users, traffic, and existing VPN credentials were preserved."
echo "Run anivpn to manage the installation. Existing customer passwords need a one-time reset to display on their private page."
echo "Backup: $backup"
