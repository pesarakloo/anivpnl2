#!/usr/bin/env bash
set -Eeuo pipefail
[[ $EUID -eq 0 ]] || { echo "Run: sudo anivpn"; exit 1; }
source /opt/anivpn/deploy/common.sh
restart_services(){
  for service in freeradius.service strongswan-starter.service anivpn-api.service nginx.service; do systemctl restart "$service"; done
  # Restart the agent before explicitly starting the dependent L2TP service.
  systemctl restart anivpn-agent.service
  systemctl restart xl2tpd.service
  health_wait
}
download_update(){
  local work
  work=$(mktemp -d)
  (
    trap 'rm -rf "$work"' EXIT
    curl -fsSL --proto '=https' --tlsv1.2 --retry 3 https://codeload.github.com/pesarakloo/anivpnl2/tar.gz/refs/heads/main -o "$work/source.tar.gz"
    tar -xzf "$work/source.tar.gz" -C "$work" --no-same-owner --no-same-permissions
    bash "$work/anivpnl2-main/upgrade.sh"
  )
}
reset_account(){
  read_config; read_account
  local panel
  panel=$(awk '/^Panel: https:\/\//{print $2;exit}' "$ETC/initial-credentials")
  [[ -n "$panel" ]] || { echo "Panel URL missing. Inspect initial-credentials."; return 1; }
  printf '%s\n%s\n' "$ADMIN_USER" "$ADMIN_PASSWORD" | (cd "$ANI"; runuser -u anivpn -- "$ANI/venv/bin/python" -m app.bootstrap reset-stdin) || return 1
  printf 'Panel: %s\nUsername: %s\nPassword: %s\nVPN PSK: %s\n' "$panel" "$ADMIN_USER" "$ADMIN_PASSWORD" "$VPN_PSK" > "$ETC/initial-credentials"
  chmod 600 "$ETC/initial-credentials"; unset ADMIN_PASSWORD
  show_credentials
}
uninstall_panel(){
  read_config
  echo "This will stop VPN and remove Ani VPN, including its database. Packages will be retained."
  echo "A root-only database/configuration backup will be created before deletion."
  read -r -p 'Type DELETE ANIVPN to continue: ' confirm </dev/tty
  [[ "$confirm" == 'DELETE ANIVPN' ]] || { echo "Cancelled."; return 0; }
  bash "$ANI/deploy/uninstall.sh"
}
menu(){
  while true; do
    printf '\n\033[1;36mAni VPN | Management CLI\033[0m\n'
    printf '  1) Update from GitHub\n  2) Restart VPN and panel services\n  3) Change administrator username/password\n  4) Issue Let\x27s Encrypt SSL certificate\n  5) Renew SSL certificate (when due)\n  6) Remove public SSL certificate\n  7) Show stored installation credentials\n  8) Service status\n  9) Uninstall Ani VPN\n  0) Exit\n'
    read -r -p 'Select an option: ' choice </dev/tty || exit
    case "$choice" in
      1) download_update || echo "Update failed; inspect output.";;
      2) echo "Active VPN connections will disconnect."; read -r -p 'Continue? [y/N]: ' yes </dev/tty; [[ "$yes" != [yY] ]] || restart_services || echo "Restart failed.";;
      3) reset_account || echo "Credential update failed.";;
      4) read -r -p 'Certificate contact email: ' email </dev/tty; ssl_issue "$email" || echo "SSL issuance failed; existing certificate preserved.";;
      5) ssl_renew || echo "SSL renewal failed.";;
      6) echo "The panel will revert to a self-signed certificate."; read -r -p 'Continue? [y/N]: ' yes </dev/tty; [[ "$yes" != [yY] ]] || ssl_remove || echo "SSL removal failed.";;
      7) show_credentials;;
      8) for unit in anivpn-api anivpn-agent anivpn-firewall freeradius xl2tpd strongswan-starter nginx postgresql; do printf '%-24s %s\n' "$unit" "$(systemctl is-active "$unit" || true)"; done; health_wait || true;;
      9) uninstall_panel; exit;;
      0) exit;;
      *) echo "Invalid choice.";;
    esac
  done
}
case "${1:-menu}" in
 menu) menu;; update) download_update;; restart) restart_services;; reset-admin) reset_account;;
 ssl-issue) ssl_issue "${2:-}";; ssl-renew) ssl_renew;; tls-refresh) read_config; (cd "$ANI"; "$ANI/venv/bin/python" -m app.tls refresh);;
 ssl-remove) ssl_remove;; credentials) show_credentials;; status) health_wait;; uninstall) uninstall_panel;;
 *) echo "Usage: anivpn [menu|update|restart|reset-admin|ssl-issue EMAIL|ssl-renew|ssl-remove|credentials|status|uninstall]"; exit 2;;
esac
