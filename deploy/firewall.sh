#!/usr/bin/env bash
set -euo pipefail
source /etc/anivpn/gateway.env
# Dedicated VPN gateway. No default-policy changes and no SSH rules.
ipset create anivpn_active hash:net,iface family inet timeout 20 -exist
ipset flush anivpn_active
iptables -w -N ANIVPN_IN 2>/dev/null || true
iptables -w -F ANIVPN_IN
iptables -w -A ANIVPN_IN -i ppp+ -j DROP
iptables -w -A ANIVPN_IN -p udp --dport 1701 -m policy --dir in --pol ipsec --mode transport -j ACCEPT
iptables -w -A ANIVPN_IN -p udp --dport 1701 -j DROP
iptables -w -A ANIVPN_IN -i "$VPN_WAN" -p udp -m multiport --dports 500,4500 -j ACCEPT
iptables -w -A ANIVPN_IN -i "$VPN_WAN" -p esp -j ACCEPT
iptables -w -A ANIVPN_IN -j RETURN
iptables -w -C INPUT -j ANIVPN_IN 2>/dev/null || iptables -w -I INPUT 1 -j ANIVPN_IN
iptables -w -N ANIVPN_FWD 2>/dev/null || true
iptables -w -F ANIVPN_FWD
iptables -w -A ANIVPN_FWD -i ppp+ -o ppp+ -j DROP
for blocked in 0.0.0.0/8 10.0.0.0/8 100.64.0.0/10 127.0.0.0/8 169.254.0.0/16 172.16.0.0/12 192.168.0.0/16 224.0.0.0/4 240.0.0.0/4; do
 iptables -w -A ANIVPN_FWD -i ppp+ -d "$blocked" -j DROP
done
iptables -w -A ANIVPN_FWD -i ppp+ -o "$VPN_WAN" -s "$VPN_POOL" -m set --match-set anivpn_active src,src -j ACCEPT
iptables -w -A ANIVPN_FWD -o ppp+ -i "$VPN_WAN" -d "$VPN_POOL" -m set --match-set anivpn_active dst,dst -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT
iptables -w -A ANIVPN_FWD -i ppp+ -j DROP
iptables -w -A ANIVPN_FWD -o ppp+ -j DROP
iptables -w -A ANIVPN_FWD -j RETURN
iptables -w -C FORWARD -j ANIVPN_FWD 2>/dev/null || iptables -w -I FORWARD 1 -j ANIVPN_FWD
iptables -w -t nat -C POSTROUTING -s "$VPN_POOL" -o "$VPN_WAN" -j MASQUERADE 2>/dev/null || iptables -w -t nat -A POSTROUTING -s "$VPN_POOL" -o "$VPN_WAN" -j MASQUERADE
ip6tables -w -C INPUT -i ppp+ -j DROP 2>/dev/null || ip6tables -w -I INPUT 1 -i ppp+ -j DROP
ip6tables -w -C FORWARD -i ppp+ -j DROP 2>/dev/null || ip6tables -w -I FORWARD 1 -i ppp+ -j DROP
ip6tables -w -C FORWARD -o ppp+ -j DROP 2>/dev/null || ip6tables -w -I FORWARD 1 -o ppp+ -j DROP
# Never expose unprotected L2TP over IPv6.
ip6tables -w -C INPUT -p udp --dport 1701 -j DROP 2>/dev/null || ip6tables -w -I INPUT 1 -p udp --dport 1701 -j DROP
