CREATE TABLE IF NOT EXISTS operators (
 id bigserial PRIMARY KEY, username varchar(48) UNIQUE NOT NULL, password_hash text NOT NULL,
 role text NOT NULL CHECK (role IN ('admin','reseller')), display_name text NOT NULL,
 active boolean NOT NULL DEFAULT true, totp_secret text, pending_totp text,
 credit bigint NOT NULL DEFAULT 0 CHECK(credit>=0), user_limit integer NOT NULL DEFAULT 100 CHECK(user_limit>=0),
 discount_pct integer NOT NULL DEFAULT 0 CHECK(discount_pct BETWEEN 0 AND 100),
 created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS plans (
 id bigserial PRIMARY KEY, name text NOT NULL, days integer NOT NULL CHECK(days BETWEEN 1 AND 3650),
 quota_bytes bigint CHECK(quota_bytes>0), price bigint NOT NULL DEFAULT 0 CHECK(price>=0),
 max_conn integer NOT NULL CHECK(max_conn BETWEEN 1 AND 32),
 down_mbps integer NOT NULL DEFAULT 0 CHECK(down_mbps BETWEEN 0 AND 10000),
 up_mbps integer NOT NULL DEFAULT 0 CHECK(up_mbps BETWEEN 0 AND 10000),
 enabled boolean NOT NULL DEFAULT true, created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS vpn_users (
 id bigserial PRIMARY KEY, username varchar(48) UNIQUE NOT NULL, display_name text NOT NULL,
 password_hash text NOT NULL, nt_hash char(32) NOT NULL, status text NOT NULL DEFAULT 'active' CHECK(status IN ('active','suspended','disabled')),
 plan_id bigint REFERENCES plans(id) ON DELETE SET NULL, reseller_id bigint REFERENCES operators(id),
 start_mode text NOT NULL CHECK(start_mode IN ('immediate','first')),
 duration_days integer NOT NULL CHECK(duration_days BETWEEN 1 AND 3650),
 activated_at timestamptz, expires_at timestamptz,
 quota_bytes bigint CHECK(quota_bytes>0), quota_rx_bytes bigint CHECK(quota_rx_bytes>0), quota_tx_bytes bigint CHECK(quota_tx_bytes>0), used_rx bigint NOT NULL DEFAULT 0, used_tx bigint NOT NULL DEFAULT 0,
 max_conn integer NOT NULL CHECK(max_conn BETWEEN 1 AND 32), down_mbps integer NOT NULL DEFAULT 0,
 up_mbps integer NOT NULL DEFAULT 0, bound_ip inet, note text NOT NULL DEFAULT '', archived boolean NOT NULL DEFAULT false,
 email text NOT NULL DEFAULT '', created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS sessions (
 id bigserial PRIMARY KEY, user_id bigint NOT NULL REFERENCES vpn_users(id), interface text NOT NULL,
 pid integer NOT NULL, pid_start text NOT NULL, boot_id text NOT NULL, peer_ip inet, vpn_ip inet NOT NULL,
 started_at timestamptz NOT NULL DEFAULT now(), ended_at timestamptz, last_seen timestamptz NOT NULL DEFAULT now(),
 rx bigint NOT NULL DEFAULT 0, tx bigint NOT NULL DEFAULT 0, disconnect_requested boolean NOT NULL DEFAULT false,
 end_reason text, applied_down integer NOT NULL DEFAULT 0, applied_up integer NOT NULL DEFAULT 0
);
CREATE UNIQUE INDEX IF NOT EXISTS one_live_interface ON sessions(interface) WHERE ended_at IS NULL;
CREATE INDEX IF NOT EXISTS sessions_live_user ON sessions(user_id) WHERE ended_at IS NULL;
CREATE INDEX IF NOT EXISTS sessions_started ON sessions(started_at);
CREATE TABLE IF NOT EXISTS traffic_hourly (
 user_id bigint NOT NULL REFERENCES vpn_users(id), bucket timestamptz NOT NULL, rx bigint NOT NULL DEFAULT 0, tx bigint NOT NULL DEFAULT 0,
 PRIMARY KEY(user_id,bucket)
);
CREATE TABLE IF NOT EXISTS login_sessions (
 token_hash char(64) PRIMARY KEY, csrf text NOT NULL, role text NOT NULL, principal_id bigint NOT NULL,
 expires_at timestamptz NOT NULL, created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS audit (
 id bigserial PRIMARY KEY, actor text NOT NULL, action text NOT NULL, target text NOT NULL DEFAULT '',
 created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS ledger (
 id bigserial PRIMARY KEY, reseller_id bigint NOT NULL REFERENCES operators(id), amount bigint NOT NULL,
 description text NOT NULL, created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS tickets (
 id bigserial PRIMARY KEY, user_id bigint NOT NULL REFERENCES vpn_users(id), subject text NOT NULL, status text NOT NULL DEFAULT 'open' CHECK(status IN ('open','closed')), created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS ticket_messages (
 id bigserial PRIMARY KEY, ticket_id bigint NOT NULL REFERENCES tickets(id), author text NOT NULL, body text NOT NULL, created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS notifications (
 id bigserial PRIMARY KEY, user_id bigint REFERENCES vpn_users(id), kind text NOT NULL, message text NOT NULL,
 dedupe text UNIQUE NOT NULL, created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS node_metrics (
 id integer PRIMARY KEY CHECK(id=1), updated_at timestamptz NOT NULL DEFAULT now(),
 data jsonb NOT NULL DEFAULT '{}'::jsonb
);
CREATE TABLE IF NOT EXISTS settings (key text PRIMARY KEY, value text NOT NULL);
INSERT INTO settings(key,value) VALUES ('brand','Ani VPN'),('node_name','Gateway 01'),('country','ایران') ON CONFLICT DO NOTHING;
-- FreeRADIUS read-only credentials. No cleartext VPN passwords.
CREATE OR REPLACE VIEW radcheck AS
 SELECT id AS id, username, 'NT-Password'::text AS attribute, '0x'||nt_hash::text AS value, ':='::text AS op
 FROM vpn_users u
 WHERE NOT archived AND status='active' AND (expires_at IS NULL OR expires_at>now())
 AND (quota_bytes IS NULL OR used_rx+used_tx<quota_bytes)
 AND (quota_rx_bytes IS NULL OR used_rx<quota_rx_bytes) AND (quota_tx_bytes IS NULL OR used_tx<quota_tx_bytes)
 AND (SELECT count(*) FROM sessions s WHERE s.user_id=u.id AND s.ended_at IS NULL AND s.last_seen>now()-interval '30 seconds')<max_conn;
CREATE OR REPLACE VIEW radreply AS
 SELECT id, username, 'Service-Type'::text AS attribute, 'Framed-User'::text AS value, ':='::text AS op FROM radcheck
 UNION ALL SELECT id+1000000000, username, 'Framed-Protocol', 'PPP', ':=' FROM radcheck
 UNION ALL SELECT id+2000000000, username, 'Framed-IP-Address','255.255.255.254', ':=' FROM radcheck;
CREATE TABLE IF NOT EXISTS radgroupcheck(id serial PRIMARY KEY, groupname text, attribute text, op text, value text);
CREATE TABLE IF NOT EXISTS radgroupreply(id serial PRIMARY KEY, groupname text, attribute text, op text, value text);
CREATE TABLE IF NOT EXISTS radusergroup(username text, groupname text, priority integer DEFAULT 1);
