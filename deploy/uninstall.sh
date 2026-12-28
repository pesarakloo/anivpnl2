#!/usr/bin/env bash
# Called only after explicit console confirmation; no package purges or global firewall resets.
set -Eeuo pipefail
umask 077
source /opt/anivpn/deploy/common.sh
read_config
backup=$(mktemp -d /root/anivpn-uninstall.XXXXXXXX)
cp -a "$ETC" "$backup/config"
runuser -u postgres -- pg_dump --format=custom anivpn > "$backup/database.dump"
pg_restore --list "$backup/database.dump" >/dev/null
cp -a /etc/nginx/conf.d/anivpn.conf /etc/xl2tpd/xl2tpd.conf /etc/ipsec.conf /etc/ipsec.secrets "$backup/"
echo "Backup saved to $backup"
for unit in anivpn-tls.timer anivpn-backup.timer anivpn-api.service xl2tpd.service strongswan-starter.service anivpn-agent.service anivpn-firewall.service freeradius.service; do
  systemctl stop "$unit" || true
  systemctl disable "$unit" || true
done
# Stop any in-flight app unit before moving files.
systemctl stop anivpn-tls.service anivpn-backup.service || true
for pair in 'INPUT ANIVPN_IN' 'FORWARD ANIVPN_FWD'; do
  read -r parent chain <<< "$pair"
  while iptables -w -C "$parent" -j "$chain" >/dev/null 2>&1; do iptables -w -D "$parent" -j "$chain"; done
  iptables -w -F "$chain" 2>/dev/null || true
  iptables -w -X "$chain" 2>/dev/null || true
done
iptables -w -t nat -D POSTROUTING -s "$VPN_POOL" -o "$VPN_WAN" -j MASQUERADE 2>/dev/null || true
for pair in 'INPUT -i ppp+' 'FORWARD -i ppp+' 'FORWARD -o ppp+'; do
  read -r chain direction iface <<< "$pair"; ip6tables -w -D "$chain" "$direction" "$iface" -j DROP 2>/dev/null || true
done
ip6tables -w -D INPUT -p udp --dport 1701 -j DROP 2>/dev/null || true
ipset destroy anivpn_active 2>/dev/null || true
cp -a "$ETC/ipsec.conf.original" /etc/ipsec.conf
cp -a "$ETC/ipsec.secrets.original" /etc/ipsec.secrets
cp -a "$ETC/xl2tpd.conf.original" /etc/xl2tpd/xl2tpd.conf
if [[ -d "$ETC/freeradius-original" ]]; then
  mv /etc/freeradius/3.0 "$backup/freeradius-ani"
  cp -a "$ETC/freeradius-original" /etc/freeradius/3.0
fi
rm -f /etc/nginx/conf.d/anivpn.conf /etc/nginx/conf.d/anivpn-acme.conf /etc/ppp/options.anivpn /etc/ppp/ip-up.d/90-anivpn /etc/ppp/ip-down.d/90-anivpn /etc/systemd/system/xl2tpd.service.d/anivpn.conf /etc/sysctl.d/90-anivpn.conf /etc/letsencrypt/renewal-hooks/deploy/90-anivpn
if nginx -t; then systemctl reload nginx; fi
if command -v certbot >/dev/null && [[ -f /etc/letsencrypt/renewal/anivpn-panel.conf ]]; then certbot delete --cert-name anivpn-panel --non-interactive || true; fi
runuser -u postgres -- psql -v ON_ERROR_STOP=1 -c 'DROP DATABASE anivpn WITH (FORCE)' -c 'DROP ROLE IF EXISTS anivpn_radius' -c 'DROP ROLE IF EXISTS anivpn'
rm -f /etc/systemd/system/anivpn-{api,agent,firewall,backup,tls}.service /etc/systemd/system/anivpn-{backup,tls}.timer /usr/local/sbin/anivpn
mv "$ANI" "$backup/application"
mv "$ETC" "$backup/removed-config"
systemctl daemon-reload
echo "Ani VPN removed. Backup: $backup"
echo "Shared packages and the current global IPv4 forwarding setting were preserved."
