#!/usr/bin/env bash
# Shared root-only runtime management.
set -Eeuo pipefail
umask 077
export LANG=C.UTF-8 LC_ALL=C.UTF-8
ANI=/opt/anivpn
ETC=/etc/anivpn
read_config(){
  [[ -f "$ETC/app.env" && ! -L "$ETC/app.env" && "$(stat -c %u "$ETC/app.env")" == 0 ]] || { echo "Ani VPN configuration not found." >&2; return 1; }
  set -a; source "$ETC/app.env"; set +a
}
health_wait(){
  local attempt result
  for attempt in {1..30}; do
    if result=$(curl -fs --connect-timeout 2 --max-time 3 http://127.0.0.1:8890/api/health 2>/dev/null) && [[ "$result" == *'"status":"ok"'* ]]; then
      echo "[OK] Ani VPN API is healthy"; return 0
    fi
    sleep 2
  done
  echo "API failed to become ready." >&2
  journalctl -u anivpn-api.service -b -n 25 --no-pager >&2 || true
  return 1
}
install_runtime(){
  install -d -m 750 -o root -g anivpn "$ETC/certs"
  if [[ ! -e "$ETC/portal.key" ]]; then
    openssl rand -base64 32 | tr -- '+/' '-_' > "$ETC/portal.key"
  fi
  chown root:anivpn "$ETC/portal.key"; chmod 640 "$ETC/portal.key"
  install -m 755 "$ANI/deploy/manage.sh" /usr/local/sbin/anivpn
  # The root helper only accepts validated certificate paths and applies them atomically.
  cat > /etc/systemd/system/anivpn-tls.service <<'UNIT'
[Unit]
Description=Ani VPN TLS certificate deployment
After=postgresql.service nginx.service
[Service]
Type=oneshot
WorkingDirectory=/opt/anivpn
EnvironmentFile=/etc/anivpn/app.env
ExecStart=/opt/anivpn/venv/bin/python -m app.tls sync
UNIT
  cat > /etc/systemd/system/anivpn-tls.timer <<'UNIT'
[Unit]
Description=Apply requested Ani VPN TLS certificate changes
[Timer]
OnBootSec=20s
OnUnitActiveSec=15s
AccuracySec=5s
[Install]
WantedBy=timers.target
UNIT
  systemctl daemon-reload
  systemctl enable --now anivpn-tls.timer
}
migrate_db(){
  read_config
  runuser -u postgres -- psql -d anivpn -v ON_ERROR_STOP=1 --single-transaction -f "$ANI/app/migrate.sql"
}
show_credentials(){
  [[ -f "$ETC/initial-credentials" ]] || { echo "Credential file not found."; return 1; }
  printf '\nPanel access (keep these credentials private):\n'
  cat "$ETC/initial-credentials"
}
read_account(){
  while :; do
    read -r -p 'Administrator username (3-48 lowercase characters): ' ADMIN_USER </dev/tty
    [[ "$ADMIN_USER" =~ ^[a-z0-9][a-z0-9._-]{2,47}$ ]] && break
    echo "Invalid username. Use lowercase letters, digits, dot, underscore or hyphen."
  done
  while :; do
    IFS= read -r -s -p 'Administrator password (choose a strong password): ' ADMIN_PASSWORD </dev/tty; echo
    IFS= read -r -s -p 'Confirm administrator password: ' ADMIN_CONFIRM </dev/tty; echo
    if [[ -n "$ADMIN_PASSWORD" && "$ADMIN_PASSWORD" == "$ADMIN_CONFIRM" && ! "$ADMIN_PASSWORD" =~ [[:cntrl:]] ]]; then break; fi
    echo "Passwords must match and must not be empty or contain control characters."
  done
  unset ADMIN_CONFIRM
}
tls_set(){
  (cd "$ANI"; "$ANI/venv/bin/python" -m app.tls set "$1" "$2")
}
prepare_acme(){
  [[ "$VPN_HOST" =~ ^[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?$ && "$VPN_HOST" == *.* && ! "$VPN_HOST" =~ ^[0-9.]+$ ]] || { echo "A public DNS hostname is required for this Certbot workflow."; return 1; }
  install -d -m 755 /var/www/anivpn-acme/.well-known/acme-challenge
  local cfg=/etc/nginx/conf.d/anivpn-acme.conf
  if [[ ! -f "$cfg" ]]; then
    cat > "$cfg" <<CONF
server {
    listen 80;
    server_name $VPN_HOST;
    location ^~ /.well-known/acme-challenge/ { root /var/www/anivpn-acme; default_type text/plain; try_files \$uri =404; }
    location / { return 404; }
}
CONF
    if ! nginx -t || ! systemctl reload nginx; then rm -f "$cfg"; nginx -t && systemctl reload nginx || true; return 1; fi
  fi
}
ssl_issue(){
  read_config
  local email="${1:-}"
  [[ -n "$email" && "$email" == *@* ]] || { echo "A valid email is required."; return 1; }
  echo "Ensure the hostname resolves to this server and inbound TCP 80 is reachable."
  prepare_acme || return 1
  if ! command -v certbot >/dev/null; then apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y certbot || return 1; fi
  certbot certonly --non-interactive --agree-tos --email "$email" --webroot -w /var/www/anivpn-acme -d "$VPN_HOST" --cert-name anivpn-panel --keep-until-expiring || return 1
  tls_set /etc/letsencrypt/live/anivpn-panel/fullchain.pem /etc/letsencrypt/live/anivpn-panel/privkey.pem || return 1
  install -d -m 755 /etc/letsencrypt/renewal-hooks/deploy
  cat > /etc/letsencrypt/renewal-hooks/deploy/90-anivpn <<'HOOK'
#!/bin/bash
if [[ "${RENEWED_LINEAGE:-}" == /etc/letsencrypt/live/anivpn-panel ]]; then
  /usr/local/sbin/anivpn tls-refresh
fi
HOOK
  chmod 755 /etc/letsencrypt/renewal-hooks/deploy/90-anivpn
  systemctl enable --now certbot.timer || echo "Check Certbot renewal scheduling."
  echo "Let's Encrypt certificate installed successfully."
}
ssl_renew(){
  read_config
  command -v certbot >/dev/null || { echo "Certbot not installed."; return 1; }
  [[ -f /etc/letsencrypt/renewal/anivpn-panel.conf ]] || { echo "No Ani VPN Let's Encrypt certificate."; return 1; }
  prepare_acme || return 1
  certbot renew --cert-name anivpn-panel || return 1
  (cd "$ANI"; "$ANI/venv/bin/python" -m app.tls refresh)
}
ssl_remove(){
  read_config
  local san="DNS:$VPN_HOST" dir="$ETC/certs"
  [[ "$VPN_HOST" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]] && san="IP:$VPN_HOST"
  openssl req -x509 -newkey rsa:3072 -sha256 -nodes -days 90 -subj "/CN=$VPN_HOST" -addext "subjectAltName=$san" -keyout "$dir/selfsigned.key" -out "$dir/selfsigned.crt" || return 1
  chmod 600 "$dir/selfsigned.key"
  tls_set "$dir/selfsigned.crt" "$dir/selfsigned.key" || return 1
  if command -v certbot >/dev/null && [[ -f /etc/letsencrypt/renewal/anivpn-panel.conf ]]; then certbot delete --cert-name anivpn-panel --non-interactive || return 1; fi
  rm -f /etc/letsencrypt/renewal-hooks/deploy/90-anivpn
  echo "Public certificate removed; panel now uses a self-signed HTTPS certificate."
}
