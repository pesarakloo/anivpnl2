"""Root-only, narrowly scoped TLS deployment; no user input is executed as a command."""
import os, sys, ipaddress, subprocess, tempfile, fcntl, secrets
from pathlib import Path
from .db import connect
from .tls_paths import validate_path
from cryptography import x509
from cryptography.hazmat.primitives import serialization
from datetime import datetime, timezone

BASE=Path('/etc/anivpn')
CERT=BASE/'panel.crt'; KEY=BASE/'panel.key'
def read_source(value,kind):
    path=Path(validate_path(value,kind))
    dest=path.resolve(strict=True)
    permitted=(BASE/'certs').resolve() if str(path).startswith('/etc/anivpn/certs/') else Path('/etc/letsencrypt/archive') if str(path).startswith('/etc/letsencrypt/live/') else BASE
    if not dest.is_relative_to(permitted) or not dest.is_file():
        raise ValueError('Certificate source is invalid.')
    for parent in (dest,*dest.parents):
        st=parent.stat()
        if st.st_uid!=0 or st.st_mode&0o022:
            raise ValueError('TLS sources must be root-owned and not group/world writable.')
    if dest.stat().st_size>1024*1024: raise ValueError('Certificate source too large.')
    return dest.read_bytes()

def check_pair(cert,key,host):
    leaf=x509.load_pem_x509_certificate(cert)
    private=serialization.load_pem_private_key(key,password=None)
    fmt=serialization.PublicFormat.SubjectPublicKeyInfo
    enc=serialization.Encoding.DER
    if leaf.public_key().public_bytes(enc,fmt)!=private.public_key().public_bytes(enc,fmt):
        raise ValueError('Certificate and key do not match.')
    if leaf.not_valid_after_utc<=datetime.now(timezone.utc): raise ValueError('Certificate is expired.')
    if leaf.not_valid_before_utc>datetime.now(timezone.utc): raise ValueError('Certificate not yet valid.')
    # Check hostname using OpenSSL's standard hostname/IP matching.
    try: ipaddress.ip_address(host); flag='-checkip'
    except ValueError: flag='-checkhost'
    r=subprocess.run(['/usr/bin/openssl','x509','-noout',flag,host],input=cert,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=10)
    if r.returncode or b'does NOT match' in r.stdout: raise ValueError('Certificate does not match panel host.')

def atomic(path,data,mode):
    fd,tmp=tempfile.mkstemp(dir=path.parent,prefix='.tls-')
    try:
        with os.fdopen(fd,'wb') as f: f.write(data); f.flush(); os.fsync(f.fileno())
        os.chmod(tmp,mode); os.replace(tmp,path)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)

def apply(cert_path,key_path,reload=True):
    cert=read_source(cert_path,'cert'); key=read_source(key_path,'key')
    check_pair(cert,key,os.environ['VPN_HOST'])
    old_cert=CERT.read_bytes() if CERT.exists() else None
    old_key=KEY.read_bytes() if KEY.exists() else None
    if cert==old_cert and key==old_key: return
    try:
        atomic(CERT,cert,0o644); atomic(KEY,key,0o600)
        subprocess.run(['/usr/sbin/nginx','-t'],check=True,timeout=20,capture_output=True)
        if reload: subprocess.run(['/usr/bin/systemctl','reload','nginx.service'],check=True,timeout=30,capture_output=True)
    except Exception:
        if old_cert is not None: atomic(CERT,old_cert,0o644)
        if old_key is not None: atomic(KEY,old_key,0o600)
        if reload: subprocess.run(['/usr/bin/systemctl','reload','nginx.service'],check=False,timeout=30,capture_output=True)
        raise

def save(c,values):
    for k,v in values.items():
        c.execute('INSERT INTO settings(key,value) VALUES (%s,%s) ON CONFLICT(key) DO UPDATE SET value=excluded.value',(k,v))

def sync(force=False):
    with open(BASE/'tls.lock','a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        with connect() as c:
            c.execute("SELECT key FROM settings WHERE key='tls_request' FOR UPDATE")
            settings={r['key']:r['value'] for r in c.execute("SELECT key,value FROM settings WHERE key LIKE 'tls_%'")}
            if not force and settings.get('tls_status')!='pending': return
            cert=settings.get('tls_cert_path',str(CERT)); key=settings.get('tls_key_path',str(KEY))
            try:
                apply(cert,key)
                save(c,{'tls_status':'ready','tls_applied_cert':cert,'tls_applied_key':key})
                print('TLS certificate is active.')
            except Exception:
                save(c,{'tls_status':'error'})
                print('TLS validation or reload failed; previous active certificate preserved.',file=sys.stderr)
                if force: c.commit(); raise SystemExit(1)

if __name__=='__main__':
    if os.geteuid()!=0: raise SystemExit('Root required.')
    action=sys.argv[1] if len(sys.argv)>1 else 'sync'
    if action=='sync': sync()
    elif action=='refresh': sync(True)
    elif action=='set' and len(sys.argv)==4:
        cert=validate_path(sys.argv[2],'cert'); key=validate_path(sys.argv[3],'key')
        with connect() as c:
            c.execute("SELECT key FROM settings WHERE key='tls_request' FOR UPDATE")
            save(c,{'tls_request':secrets.token_hex(16),'tls_cert_path':cert,'tls_key_path':key,'tls_status':'pending'})
        sync(True)
    else: raise SystemExit('Invalid TLS action.')
