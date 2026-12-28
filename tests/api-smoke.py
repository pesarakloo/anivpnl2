"""API smoke checks with an in-memory database fixture; not a PostgreSQL integration test."""
import sys, types, os, tempfile, pathlib
ROOT=pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
# The fixture replaces database access deliberately; psycopg is not needed for this test.
db=types.ModuleType('app.db')
db.connect=lambda: None
db.audit=lambda *a,**k: None
sys.modules['app.db']=db
from fastapi.testclient import TestClient
from cryptography.fernet import Fernet
from app import main
from app.portal import new_link, seal
from app.security import token_hash
from datetime import datetime,timezone,timedelta
class Result:
    def __init__(self,row=None,rows=None): self.row=row;self.rows=rows or []
    def fetchone(self): return self.row
    def fetchall(self): return self.rows
    def __iter__(self): return iter(self.rows)
class Conn:
    def __enter__(self):return self
    def __exit__(self,*args):return False
    def execute(self,sql,params=()):
        if 'portal_token_hash=%s' in sql and 'SELECT' in sql:
            return Result(dict(row) if params[0]==row['portal_token_hash'] and not row['archived'] else None)
        if 'SELECT u.* FROM vpn_users' in sql:return Result(dict(row) if params[0]==row['id'] and not row['archived'] else None)
        if 'UPDATE vpn_users SET portal_token_hash=' in sql:
            row.update(portal_token_hash=params[0],portal_token_cipher=params[1]);return Result()
        if sql.startswith('UPDATE vpn_users SET '):
            fields=sql.split(' SET ',1)[1].split(' WHERE ',1)[0].split(',')
            row.update({field.split('=')[0]:value for field,value in zip(fields,params)})
            return Result()
        if 'UPDATE sessions SET disconnect_requested' in sql:
            disconnects.append(params[0]);return Result()
        if 'SELECT key,value FROM settings' in sql:return Result(rows=[{'key':'brand','value':'Ani VPN'}])
        if 'SELECT 1' in sql:return Result({'ok':1})
        raise AssertionError(sql)
with tempfile.TemporaryDirectory() as d:
    key=pathlib.Path(d)/'key';key.write_bytes(Fernet.generate_key());os.environ['PORTAL_KEY_FILE']=str(key);os.environ['VPN_HOST']='vpn.example.test';os.environ['VPN_PSK']='dummy-key'
    token,digest,encrypted=new_link()
    row={'id':1,'archived':False,'username':'test01','display_name':'Test','state':'active','online':1,'max_conn':2,'used_rx':10,'used_tx':20,'quota_bytes':100,'expires_at':datetime.now(timezone.utc),'duration_days':30,'portal_token_hash':digest,'portal_token_cipher':encrypted,'portal_password_cipher':seal('test-password-123')}
    row.update(status='active',activated_at=datetime.now(timezone.utc),start_mode='immediate',bound_ip=None,down_mbps=0,up_mbps=0,email='',note='')
    disconnects=[]
    main.connect=lambda:Conn()
    main.app.dependency_overrides[main.session_auth]=lambda:{'id':1,'username':'admin','role':'admin'}
    client=TestClient(main.app)
    for endpoint in ['plans','resellers','ledger','tickets','customer']:
        assert client.get('/api/'+endpoint).status_code==404, endpoint
    assert client.get('/customer').status_code==200
    assert client.get('/api/public/customer').status_code==404
    assert client.get('/api/public/customer',headers={'Authorization':'Bearer '+'a'*43}).status_code==404
    res=client.get('/api/public/customer',headers={'Authorization':'Bearer '+token})
    assert res.status_code==200,res.text
    data=res.json();assert data['remaining_bytes']==70 and data['online']==1 and data['password']=='test-password-123'
    assert 'portal_token_hash' not in data and 'id' not in data and res.headers['Cache-Control']=='no-store'
    res=client.post('/api/users/1/portal-link',json={'rotate':True})
    assert res.status_code==200,res.text
    new=res.json()['portal_token'];assert new!=token and row['portal_token_hash']==token_hash(new)
    assert client.get('/api/public/customer',headers={'Authorization':'Bearer '+token}).status_code==404
    assert client.get('/api/public/customer',headers={'Authorization':'Bearer '+new}).status_code==200
    # Editing allowance retains consumption, and extending does not disconnect active users.
    future=datetime.now(timezone.utc)+timedelta(days=70)
    edit=client.patch('/api/users/1',json={'quota_gb':20.5,'expires_at':future.isoformat(),'status':'active','max_conn':2,'bound_ip':None})
    assert edit.status_code==200,edit.text
    assert row['quota_bytes']==20.5*main.GB and row['used_rx']==10 and row['used_tx']==20
    assert row['expires_at']==future and not disconnects
    data=client.get('/api/public/customer',headers={'Authorization':'Bearer '+new}).json()
    assert data['remaining_bytes']==20.5*main.GB-30
    assert client.patch('/api/users/1',json={'quota_gb':None}).status_code==200 and row['quota_bytes'] is None
    assert client.patch('/api/users/1',json={'expires_at':None}).status_code==422
    assert client.patch('/api/users/1',json={'expires_at':'2027-01-01T10:00:00'}).status_code==422
    row['used_rx']=2*main.GB
    assert client.patch('/api/users/1',json={'quota_gb':1}).status_code==200 and disconnects==[1]
    assert client.get('/api/public/customer',headers={'Authorization':'Bearer '+new}).json()['remaining_bytes']==0
    assert client.patch('/api/users/1',json={'expires_at':(datetime.now(timezone.utc)-timedelta(days=1)).isoformat()}).status_code==200 and disconnects==[1,1]
    row.update(activated_at=None,expires_at=None,start_mode='first')
    assert client.patch('/api/users/1',json={'duration_days':45}).status_code==200 and row['duration_days']==45 and row['activated_at'] is None
    assert client.patch('/api/users/1',json={'expires_at':future.isoformat()}).status_code==200 and row['activated_at'] is not None and row['start_mode']=='immediate'
    for pw in ('a','x'*400):
        assert main.Login(username='admin',password=pw).password==pw
        assert main.PasswordChange(current=pw,password=pw).password==pw
        assert main.TOTPConfirm(code='123456',password=pw).password==pw
    assert client.get('/assets/fonts/persian-regular.woff').status_code==200
    row['archived']=True
    assert client.get('/api/public/customer',headers={'Authorization':'Bearer '+new}).status_code==404
    assert client.post('/api/login',json={'username':'a','password':'a','kind':'customer'}).status_code==422
    assert client.put('/api/settings/tls',json={'cert_path':'/etc/passwd','key_path':'/etc/shadow'}).status_code==422
print('PASS: restricted customer bearer endpoint, revoked and archived links, usage calculation, no-store, admin-only login, removed legacy routes, editable quota and expiry, password length flexibility, font assets and invalid TLS path')
