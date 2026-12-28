"""Offline regression checks (no live VPN services modified)."""
from pathlib import Path
import sys, subprocess, ast, tempfile, os
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from app.security import valid_admin_password,nt_hash,password_hash,verify_password,verify_totp,totp_secret,make_password,token_hash
from app.portal import seal,unseal,new_link,valid_token
from app.tls_paths import validate_path
from cryptography.fernet import Fernet
assert nt_hash('')=='31d6cfe0d16ae931b73c59d7e0c089c0'
assert nt_hash('password')=='8846f7eaee8fb117ad06bdd830b7586c'
assert valid_admin_password('x') and valid_admin_password('x'*400)
assert not valid_admin_password('') and not valid_admin_password('a\n')
assert verify_password('x'*400,password_hash('x'*400))
for answer in ('yes','YES','Yes','yEs'):
    subprocess.run(['bash','-c','[[ "${1,,}" == yes ]]','test',answer],check=True)
for font in ('persian-regular.woff','persian-bold.woff'):
    assert (ROOT/'web/fonts'/font).read_bytes()[:4]==b'wOFF'
assert 'SIL OPEN FONT LICENSE' in (ROOT/'web/fonts/OFL.txt').read_text()
p=make_password();h=password_hash(p)
assert verify_password(p,h) and not verify_password(p+'!',h)
assert verify_totp('GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ','287082',59)
assert not verify_totp(totp_secret(),'invalid')
with tempfile.TemporaryDirectory() as d:
    key=Path(d)/'key';key.write_bytes(Fernet.generate_key())
    os.environ['PORTAL_KEY_FILE']=str(key)
    cipher=seal('test-password-123')
    assert 'test-password-123' not in cipher and unseal(cipher)=='test-password-123'
    token,digest,encrypted=new_link()
    assert valid_token(token) and token_hash(token)==digest and unseal(encrypted)==token
    assert token not in encrypted and new_link()[0]!=token and not valid_token('abc')
    assert unseal(None) is None and unseal('corrupted') is None
    key.write_bytes(Fernet.generate_key())
    assert unseal(cipher) is None
assert validate_path('/etc/letsencrypt/live/anivpn-panel/fullchain.pem','cert')
assert validate_path('/etc/anivpn/certs/custom.key','key')
for bad in ('/etc/shadow','/etc/anivpn/certs/../app.env','/etc/letsencrypt/live/x/../../shadow','/etc/anivpn/certs/a;cmd.key'):
    try: validate_path(bad,'key')
    except ValueError: pass
    else: raise AssertionError(bad)
for py in list((ROOT/'app').glob('*.py'))+list((ROOT/'tests').glob('*.py'))+list((ROOT/'deploy').glob('*.py')): ast.parse(py.read_text())
for shell in [*ROOT.glob('*.sh'),*(ROOT/'deploy').glob('*.sh')]:subprocess.run(['bash','-n',str(shell)],check=True)
installer=(ROOT/'install.sh').read_text()
assert '\nrequire chap = no\n' in installer and '\nrequire chap = yes\n' not in installer
assert '\nrequire authentication = yes\n' in installer and '\nrequire-mschap-v2\n' in installer and '\nlock\n' not in installer
assert 'read_account' in installer and 'health_wait' in installer and 'show_credentials' in installer
assert 'adminpass=$(openssl' not in installer.lower()
for js in (ROOT/'web').glob('*.js'):subprocess.run(['node','--check',str(js)],check=True)
assert 'lang="en" dir="ltr"' in (ROOT/'web/index.html').read_text()
api=(ROOT/'app/main.py').read_text()
for endpoint in ('/api/plans','/api/resellers','/api/ledger','/api/tickets','/api/customer'):
    assert endpoint not in api
assert '/api/public/customer' in api and 'portal_token_hash' in api
print('PASS: password/hash/TOTP, encrypted customer links, TLS path restrictions, English-first UI, removed routes, PPP config, Python/JS/Bash syntax')
