"""Offline checks. A real Ubuntu/RADIUS/PPP integration test is still required."""
from pathlib import Path
import sys, subprocess, ast
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from app.security import nt_hash,password_hash,verify_password,verify_totp,totp_secret,make_password
assert nt_hash('')=='31d6cfe0d16ae931b73c59d7e0c089c0'
assert nt_hash('password')=='8846f7eaee8fb117ad06bdd830b7586c'
p=make_password();h=password_hash(p)
assert verify_password(p,h) and not verify_password(p+'!',h)
assert verify_totp('GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ','287082',59)
assert not verify_totp(totp_secret(),'invalid')
for py in list((ROOT/'app').glob('*.py'))+list((ROOT/'tests').glob('*.py')):ast.parse(py.read_text())
for shell in [ROOT/'install.sh', ROOT/'repair-ppp.sh', *(ROOT/'deploy').glob('*.sh')]:subprocess.run(['bash','-n',str(shell)],check=True)
installer=(ROOT/'install.sh').read_text()
assert '\nrequire chap = no\n' in installer and '\nrequire chap = yes\n' not in installer
assert '\nrequire authentication = yes\n' in installer and '\nrequire-mschap-v2\n' in installer
assert '\nlock\n' not in installer
subprocess.run(['node','--check',str(ROOT/'web/app.js')],check=True)
print('PASS: NT hash test vectors, scrypt verification, TOTP test vector, Python/JS/Bash syntax')
