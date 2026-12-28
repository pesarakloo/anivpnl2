# Ani VPN

**A centralized L2TP/IPsec VPN management panel for Ubuntu 24.04 LTS.**

Manage users, total data quotas, validity, concurrent devices and bandwidth from an English-first, responsive web console with Persian language support. Ani VPN integrates strongSwan, xl2tpd, PPP, FreeRADIUS and PostgreSQL on a dedicated VPN gateway.

## Install

On a fresh, dedicated Ubuntu 24.04 LTS server, take a snapshot and run:

```bash
curl -fsSL https://raw.githubusercontent.com/pesarakloo/anivpnl2/main/setup-en.sh | sudo bash
```

The interactive installer asks for the server hostname, your administrator username and password, and optional Let's Encrypt issuance. The final screen displays the HTTPS panel URL, login and IPsec pre-shared key.

## Features

- English (LTR) by default; Persian (RTL) with a bundled Persian-friendly font and light/dark themes.
- Live dashboard, connection history, usage, editable total quota and exact account expiry, and device limits.
- Private customer links with live remaining data, connected devices, account status and copyable L2TP/IPsec credentials.
- Administrator-only login, two-factor authentication, audit logs, CSV export and bulk user management.
- Automatic HTTPS issuance and renewal through Certbot; validated custom certificate paths.
- Interactive root console: type `anivpn` to update, restart, change administrator credentials, issue/renew/remove SSL, view status or uninstall.

## Requirements & security

- A dedicated Ubuntu 24.04 VPS with PPP/L2TP kernel support; allow UDP 500/4500 and ESP at the provider firewall. Never expose unprotected UDP 1701.
- For Let's Encrypt HTTP-01, point the domain to the server and allow inbound TCP 80. The panel defaults to TCP 8443. Use a valid trusted HTTPS certificate before distributing customer links.
- A customer link is a secret bearer link that exposes connection credentials; share privately and rotate if exposed. Existing VPN passwords from earlier versions cannot be recovered from hashes; reset them once if the customer page should display them.
- Back up PostgreSQL and the root-protected `/etc/anivpn` configuration, including `portal.key`. Test a real VPN client and quota enforcement before serving customers.

[Installation, upgrade and TLS guide](docs/INSTALL.md) · [راهنمای فارسی](docs/INSTALL-fa.md) · [Telegram @anivpn](https://t.me/anivpn)
