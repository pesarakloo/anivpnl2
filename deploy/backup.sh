#!/usr/bin/env bash
set -euo pipefail
umask 077
mkdir -p /var/backups/anivpn
tmp=$(mktemp /var/backups/anivpn/.db.XXXXXX)
trap 'rm -f "$tmp"' EXIT
runuser -u postgres -- pg_dump --format=custom anivpn > "$tmp"
pg_restore --list "$tmp" >/dev/null
mv "$tmp" "/var/backups/anivpn/db-$(date -u +%Y%m%dT%H%M%SZ).dump"
find /var/backups/anivpn -maxdepth 1 -name 'db-*.dump' -mtime +14 -delete
