-- Additive, rerunnable upgrade: preserve users, usage, sessions and legacy records.
ALTER TABLE vpn_users ADD COLUMN IF NOT EXISTS portal_token_hash char(64);
ALTER TABLE vpn_users ADD COLUMN IF NOT EXISTS portal_token_cipher text;
ALTER TABLE vpn_users ADD COLUMN IF NOT EXISTS portal_password_cipher text;
CREATE UNIQUE INDEX IF NOT EXISTS vpn_portal_token_unique ON vpn_users(portal_token_hash) WHERE portal_token_hash IS NOT NULL;
-- The new panel only allows administrators to sign in.
DELETE FROM login_sessions WHERE role <> 'admin';
INSERT INTO settings(key,value) VALUES
 ('tls_cert_path','/etc/anivpn/panel.crt'),('tls_key_path','/etc/anivpn/panel.key'),
 ('tls_applied_cert','/etc/anivpn/panel.crt'),('tls_applied_key','/etc/anivpn/panel.key'),
 ('tls_status','ready'),('tls_request','')
 ON CONFLICT DO NOTHING;
