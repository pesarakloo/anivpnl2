#!/usr/bin/env bash
set -euo pipefail
umask 077
install -d -m 700 /var/backups/anivpn
if [[ -f /etc/anivpn/portal.key ]]; then
  if [[ ! -f /var/backups/anivpn/portal.key ]]; then install -m 600 /etc/anivpn/portal.key /var/backups/anivpn/portal.key; fi
  cmp -s /etc/anivpn/portal.key /var/backups/anivpn/portal.key || { echo "Portal encryption key differs from backup; preserve both keys and investigate."; exit 1; }
fi
tmp=$(mktemp /var/backups/anivpn/.db.XXXXXX)
trap 'rm -f "$tmp"' EXIT
runuser -u postgres -- pg_dump --format=custom anivpn > "$tmp"
pg_restore --list "$tmp" >/dev/null
mv "$tmp" "/var/backups/anivpn/db-$(date -u +%Y%m%dT%H%M%SZ).dump"
find /var/backups/anivpn -maxdepth 1 -name 'db-*.dump' -mtime +14 -delete
