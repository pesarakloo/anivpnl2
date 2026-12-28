# Ani VPN administration

## Initial installation

Use the single installation command on the main README, on a dedicated Ubuntu 24.04 LTS host. Set the hostname, confirm the dedicated-server changes with yes (any letter case), choose a lowercase administrator username and enter a nonempty password (hidden during typing; a strong, unique password is recommended).

If a hostname is provided, the installer offers to obtain a Let's Encrypt certificate. For issuance, DNS A/AAAA records must point at the correct server, and TCP 80 must be reachable by the certificate authority. If issuance fails, the panel retains its self-signed HTTPS certificate and reports the failure; retry via the console after DNS/firewall correction. No unencrypted admin login is served. At the end, the installer waits for the local API and prints panel URL, username, chosen password and shared IPsec key. Keep these details private.

Custom existing certificate pairs can be supplied through `--tls-cert` and `--tls-key` in the bootstrap. The installed Nginx pair is `/etc/anivpn/panel.crt` and `/etc/anivpn/panel.key`.

## Existing installations

Do not reinstall a running server. To upgrade from an earlier version that does not yet have the CLI:

```bash
curl -fsSL https://raw.githubusercontent.com/pesarakloo/anivpnl2/main/setup-en.sh | sudo bash -s -- --update
```

The updater takes a root-only database and configuration backup, performs additive database changes, upgrades the application and verifies API health. Legacy plan, reseller and ticket records are retained for backup/compatibility, but there are no management pages or endpoints for these modules. Existing directional quotas are preserved; new users have one total data quota. Account and traffic history are retained. The API briefly restarts. On a subsequent upgrade use the CLI menu (option 1).

## Console

Run `sudo anivpn` (or simply `anivpn` as root):

- Update the existing installation from GitHub.
- Restart VPN and panel services (active tunnels may disconnect).
- Change the administrator username and password; existing admin sessions are revoked, and configured 2FA is retained.
- Issue, renew when due, or remove the public certificate.
- View stored initial/console-reset login information and service health.
- Uninstall with explicit confirmation and a root-only database/config backup. Shared packages and global IPv4 forwarding configuration are preserved. The Ani VPN database, roles, service units and project-specific rules are removed. A new fresh install requires a dedicated clean host because packages remain.

A web-based password change does not update the initial-credentials file. Use the console reset if the current password is forgotten.

## SSL and manual paths

Let’s Encrypt uses HTTP-01 through Nginx's webroot. The deployed certificate and key are copied into the fixed Nginx paths `/etc/anivpn/panel.crt` and `/etc/anivpn/panel.key`; the Settings page shows the original source paths and application status. Certbot uses `/etc/letsencrypt/live/anivpn-panel/fullchain.pem` and `privkey.pem`. Renewal is scheduled by the Certbot timer and the deploy hook refreshes the active files. For manual paths, place trusted certificate files in root-owned `/etc/anivpn/certs/` (or use the standard Let's Encrypt live paths), enter the full paths in Settings and select Apply. The root service validates matching keys, expiry, hostname and Nginx configuration before reloading. Failed applications leave the previous certificate in place. Removing public SSL switches to a self-signed certificate, not plaintext HTTP; stop sharing customer links until trusted HTTPS has been restored.

## Customer links

Select **Customer link** on any VPN user's row; the portal URL is copyable and can be rotated. Anyone with the URL can view that user's connection details. It contains a random secret in the browser fragment rather than the HTTP URL. The server validates a hashed token; the recoverable token and password are encrypted with a server-local Fernet key. The key must be included in protected backups. No customer username/password login is offered. New or reset passwords are available on the private page; pre-upgrade passwords cannot be recovered. Archived accounts invalidate their links.

## Diagnostics

Use `anivpn status`, `journalctl -u anivpn-api -n 50 --no-pager`, or VPN-specific logs `journalctl -b -t pppd -t xl2tpd -n 100 --no-pager`. Recheck an interrupted installation using the bootstrap with `--finish` only after resolving service errors. Do not post passwords, PSKs, bearer links or private keys in support logs.
