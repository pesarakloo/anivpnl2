"""Bootstrap or reset the administrator. Credentials travel through stdin, not argv."""
import sys, re, getpass
from .db import connect, audit
from .security import password_hash, valid_admin_password

def validate(username,password):
    if not re.fullmatch(r'[a-z0-9][a-z0-9._-]{2,47}',username):
        raise SystemExit('Username must be 3–48 lowercase letters, digits, dot, underscore or hyphen.')
    if not valid_admin_password(password):
        raise SystemExit('Password must not be empty or contain control characters.')

if __name__=='__main__':
    mode=sys.argv[1] if len(sys.argv)>1 else 'create'
    if mode=='reset':
        username=input('New administrator username: ').strip()
        password=getpass.getpass('New administrator password: ')
        if password!=getpass.getpass('Confirm administrator password: '): raise SystemExit('Passwords do not match.')
    elif mode in ('create','reset-stdin'):
        username=sys.stdin.readline().rstrip('\n')
        password=sys.stdin.readline().rstrip('\n')
    else: raise SystemExit('Unknown bootstrap mode.')
    validate(username,password)
    with connect() as c:
        if mode=='create':
            r=c.execute("INSERT INTO operators(username,password_hash,role,display_name) VALUES (%s,%s,'admin','Administrator') ON CONFLICT(username) DO NOTHING RETURNING id",(username,password_hash(password))).fetchone()
            if not r: raise SystemExit('Administrator already exists.')
        else:
            rows=c.execute("SELECT id FROM operators WHERE role='admin' ORDER BY id FOR UPDATE").fetchall()
            if len(rows)!=1: raise SystemExit('Expected exactly one administrator; contact your system administrator.')
            uid=rows[0]['id']
            if c.execute('SELECT id FROM operators WHERE username=%s AND id<>%s',(username,uid)).fetchone(): raise SystemExit('Username already exists.')
            c.execute('UPDATE operators SET username=%s,password_hash=%s,active=true WHERE id=%s',(username,password_hash(password),uid))
            c.execute("DELETE FROM login_sessions WHERE role='admin' AND principal_id=%s",(uid,))
            audit(c,'console','administrator.reset',username)
    if mode in ('reset','reset-stdin'): print('Administrator credentials updated. Existing web sessions revoked. Two-factor authentication is unchanged.')
