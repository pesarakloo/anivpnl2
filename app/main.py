import os, secrets, time, threading, ipaddress, csv, io, re
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Literal
from fastapi import FastAPI, Request, Response, Depends, HTTPException, Query
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, ConfigDict, AwareDatetime
from .db import connect, audit
from .security import valid_admin_password, password_hash, verify_password, nt_hash, make_password, token_hash, totp_secret, verify_totp
from .portal import seal, unseal, new_link, valid_token
from .tls_paths import validate_path

app=FastAPI(title="Ani VPN API",version="2.1",docs_url=None,redoc_url=None,openapi_url=None)
WEB=Path(__file__).resolve().parents[1]/'web'
GB=1024**3
COOKIE='anivpn_session'
DUMMY=password_hash(secrets.token_urlsafe(24))
attempts={}; attempt_lock=threading.Lock()
def error(code,msg): raise HTTPException(code,msg)
def require(a,*roles):
    if a['role'] not in roles: error(403,'Access denied.')
def actor(a): return f"{a['role']}:{a['username']}"
def slug(v):
    import re
    if not re.fullmatch(r'[a-z0-9][a-z0-9._-]{2,47}',v): error(422,'Username must be 3–48 lowercase letters, digits, ._-')
    return v
def valid_password(v):
    if not 12<=len(v)<=128 or any(ord(x)<32 for x in v): error(422,'Password must be 12–128 printable characters.')
    return v
def limit_ip(v):
    if not v: return None
    try: return str(ipaddress.IPv4Address(v))
    except ValueError: error(422,'Enter a valid IPv4 address.')
def scope(a,alias='u'):
    require(a,'admin')
    return 'TRUE',[]
def user_row(c,a,uid,lock=False):
    s,p=scope(a)
    row=c.execute(f'SELECT u.* FROM vpn_users u WHERE u.id=%s AND NOT archived AND {s}'+(' FOR UPDATE' if lock else ''),[uid,*p]).fetchone()
    if not row: error(404,'User not found.')
    return row
def session_auth(request:Request):
    token=request.cookies.get(COOKIE,'')
    if not token or len(token)>100: error(401,'Sign in first.')
    with connect() as c:
        ses=c.execute('SELECT * FROM login_sessions WHERE token_hash=%s AND expires_at>now()',(token_hash(token),)).fetchone()
        if not ses or ses['role']!='admin': error(401,'Session expired')
        table='operators'
        item=c.execute(f'SELECT * FROM {table} WHERE id=%s',(ses['principal_id'],)).fetchone()
        if not item or not item['active'] or item['role']!='admin': error(401,'Account is inactive.')
        if request.method not in ('GET','HEAD','OPTIONS') and not secrets.compare_digest(request.headers.get('x-csrf-token',''),ses['csrf']): error(403,'Invalid CSRF token.')
        return dict(role=ses['role'],id=item['id'],username=item['username'],display_name=item['display_name'],csrf=ses['csrf'],totp_enabled=bool(item.get('totp_secret')))
A=Depends(session_auth)
@app.middleware('http')
async def security_headers(request,call_next):
    response=await call_next(request)
    response.headers['X-Content-Type-Options']='nosniff'
    response.headers['X-Frame-Options']='DENY'
    response.headers['Referrer-Policy']='no-referrer'
    response.headers['Content-Security-Policy']="default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
    if request.url.path.startswith('/api') or request.url.path=='/customer': response.headers['Cache-Control']='no-store'
    return response
class Login(BaseModel):
    username:str=Field(max_length=48); password:str; kind:Literal['operator']='operator'; code:str=Field(default='',max_length=8)
@app.post('/api/login')
def login(b:Login, request:Request,response:Response):
    if 'application/json' not in request.headers.get('content-type',''): error(415,'JSON required')
    ip=request.client.host if request.client else 'unknown'
    now=time.monotonic(); key=(ip,b.username.lower(),b.kind)
    with attempt_lock:
        if len(attempts)>5000:
            for k,(_,t) in list(attempts.items()):
                if now-t>900: attempts.pop(k,None)
            if len(attempts)>5000: error(429,'Try again later.')
        n,t=attempts.get(key,(0,now))
        if now-t>900: n,t=0,now
        if n>=8: error(429,'Too many attempts. Try again in 15 minutes.')
        attempts[key]=(n+1,t)
    with connect() as c:
        table='operators'
        item=c.execute(f'SELECT * FROM {table} WHERE username=%s',(b.username.lower(),)).fetchone()
        good=verify_password(b.password,item['password_hash'] if item else DUMMY)
        if not good or not item or not item['active'] or item['role']!='admin': error(401,'Incorrect username or password.')
        if b.kind=='operator' and item.get('totp_secret') and not verify_totp(item['totp_secret'],b.code): error(401,'A valid two-factor code is required.')
        role='admin'
        token=secrets.token_urlsafe(32); csrf=secrets.token_urlsafe(24)
        c.execute('DELETE FROM login_sessions WHERE expires_at<now()')
        c.execute("INSERT INTO login_sessions(token_hash,csrf,role,principal_id,expires_at) VALUES (%s,%s,%s,%s,now()+interval '12 hours')",(token_hash(token),csrf,role,item['id']))
        audit(c,f'{role}:{item["username"]}','login')
        c.commit()
    with attempt_lock: attempts.pop(key,None)
    response.set_cookie(COOKIE,token,httponly=True,secure=True,samesite='strict',max_age=43200,path='/')
    return {'role':role,'csrf':csrf}
@app.post('/api/logout')
def logout(request:Request,response:Response,a=A):
    with connect() as c: c.execute('DELETE FROM login_sessions WHERE token_hash=%s',(token_hash(request.cookies[COOKIE]),))
    response.delete_cookie(COOKIE,path='/',secure=True,httponly=True,samesite='strict')
    return {'ok':True}
@app.get('/api/me')
def me(a=A):
    with connect() as c: settings={x['key']:x['value'] for x in c.execute('SELECT key,value FROM settings')}
    return {**a,'brand':settings.get('brand','Ani VPN'),'node_name':settings.get('node_name','Gateway 01')}
USERCOLS="""u.id,u.username,u.display_name,u.status,u.start_mode,u.duration_days,u.activated_at,u.expires_at,u.quota_bytes,u.quota_rx_bytes,u.quota_tx_bytes,u.used_rx,u.used_tx,u.max_conn,u.down_mbps,u.up_mbps,host(u.bound_ip) AS bound_ip,u.note,u.email,u.created_at,
 (SELECT count(*) FROM sessions s WHERE s.user_id=u.id AND s.ended_at IS NULL AND s.last_seen>now()-interval '30 seconds') AS online,
 CASE WHEN u.status<>'active' THEN u.status WHEN u.expires_at<=now() THEN 'expired' WHEN (u.quota_bytes IS NOT NULL AND u.used_rx+u.used_tx>=u.quota_bytes) OR (u.quota_rx_bytes IS NOT NULL AND u.used_rx>=u.quota_rx_bytes) OR (u.quota_tx_bytes IS NOT NULL AND u.used_tx>=u.quota_tx_bytes) THEN 'exhausted' WHEN u.expires_at IS NULL THEN 'pending' ELSE 'active' END AS state"""
@app.get('/api/users')
def users(a=A,q:str=Query('',max_length=80),state:str='',limit:int=Query(1000,ge=1,le=1000),offset:int=Query(0,ge=0)):
    require(a,'admin')
    s,p=scope(a)
    with connect() as c:
        sub=f'SELECT {USERCOLS} FROM vpn_users u WHERE NOT u.archived AND {s} AND (u.username ILIKE %s OR u.display_name ILIKE %s)'
        return c.execute(f"SELECT * FROM ({sub}) x WHERE (%s='' OR x.state=%s) ORDER BY created_at DESC LIMIT %s OFFSET %s",[*p,'%'+q+'%','%'+q+'%',state,state,limit,offset]).fetchall()
class UserIn(BaseModel):
    model_config=ConfigDict(extra="forbid")
    username:str=Field(min_length=3,max_length=48)
    display_name:str=Field(default='',max_length=100); password:str|None=Field(default=None,max_length=128)
    duration_days:int=Field(default=30,ge=1,le=3650)
    quota_gb:float|None=Field(default=None,ge=0.01,le=1000000); max_conn:int=Field(default=1,ge=1,le=32)
    down_mbps:int=Field(default=0,ge=0,le=10000); up_mbps:int=Field(default=0,ge=0,le=10000)
    start_mode:Literal['immediate','first']='immediate'; bound_ip:str|None=Field(default=None,max_length=45)
    note:str=Field(default='',max_length=2000); email:str=Field(default='',max_length=254)
class UserPatch(BaseModel):
    model_config=ConfigDict(extra="forbid")
    display_name:str|None=Field(default=None,max_length=100); status:Literal['active','suspended','disabled']|None=None
    password:str|None=Field(default=None,max_length=128); max_conn:int|None=Field(default=None,ge=1,le=32)
    down_mbps:int|None=Field(default=None,ge=0,le=10000); up_mbps:int|None=Field(default=None,ge=0,le=10000)
    bound_ip:str|None=Field(default=None,max_length=45); note:str|None=Field(default=None,max_length=2000)
    email:str|None=Field(default=None,max_length=254)
    quota_gb:float|None=Field(default=None,ge=0.01,le=1000000,allow_inf_nan=False)
    expires_at:AwareDatetime|None=None
    duration_days:int|None=Field(default=None,ge=1,le=3650)
@app.post('/api/users')
def create_user(b:UserIn,a=A):
    require(a,'admin'); name=slug(b.username); pw=valid_password(b.password or make_password())
    from psycopg.errors import UniqueViolation
    token,digest,encrypted=new_link()
    now=datetime.now(timezone.utc) if b.start_mode=='immediate' else None
    with connect() as c:
        try:
            row=c.execute("""INSERT INTO vpn_users(username,display_name,password_hash,nt_hash,start_mode,duration_days,activated_at,expires_at,quota_bytes,max_conn,down_mbps,up_mbps,bound_ip,note,email,portal_token_hash,portal_token_cipher,portal_password_cipher)
              VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",(name,b.display_name or name,password_hash(pw),nt_hash(pw),b.start_mode,b.duration_days,now,now+timedelta(days=b.duration_days) if now else None,int(b.quota_gb*GB) if b.quota_gb else None,b.max_conn,b.down_mbps,b.up_mbps,limit_ip(b.bound_ip),b.note,b.email,digest,encrypted,seal(pw))).fetchone()
        except UniqueViolation: error(409,'Username already exists.')
        c.execute('INSERT INTO notifications(user_id,kind,message,dedupe) VALUES (%s,%s,%s,%s)',(row['id'],'created','Created account '+name,'created:'+str(row['id'])))
        audit(c,actor(a),'user.create',name)
        return {'id':row['id'],'username':name,'password':pw,'portal_token':token}
class PortalLinkIn(BaseModel):
    rotate:bool=False
@app.post('/api/users/{uid}/portal-link')
def portal_link(uid:int,b:PortalLinkIn,a=A):
    require(a,'admin')
    with connect() as c:
        row=user_row(c,a,uid,True)
        token=unseal(row['portal_token_cipher'])
        if b.rotate or not token or not valid_token(token) or token_hash(token)!=row['portal_token_hash']:
            token,digest,encrypted=new_link()
            c.execute('UPDATE vpn_users SET portal_token_hash=%s,portal_token_cipher=%s WHERE id=%s',(digest,encrypted,uid))
            audit(c,actor(a),'portal.rotate' if b.rotate else 'portal.create',row['username'])
        return {'portal_token':token,'username':row['username'],'password_available':bool(unseal(row['portal_password_cipher']))}
@app.get('/api/public/customer')
def public_customer(request:Request):
    auth=request.headers.get('authorization','')
    token=auth[7:] if auth.startswith('Bearer ') else ''
    if not valid_token(token): error(404,'Invalid or revoked customer link.')
    with connect() as c:
        u=c.execute(f'SELECT {USERCOLS},u.portal_password_cipher FROM vpn_users u WHERE NOT archived AND portal_token_hash=%s',(token_hash(token),)).fetchone()
        if not u: error(404,'Invalid or revoked customer link.')
        settings={r['key']:r['value'] for r in c.execute("SELECT key,value FROM settings WHERE key='brand'")}
    used=int(u['used_rx'])+int(u['used_tx'])
    return {'brand':settings.get('brand','Ani VPN'),'username':u['username'],'display_name':u['display_name'],'state':u['state'],'online':u['online'],'max_conn':u['max_conn'],'expires_at':u['expires_at'],'duration_days':u['duration_days'],'quota_bytes':u['quota_bytes'],'used_bytes':used,'remaining_bytes':None if u['quota_bytes'] is None else max(0,int(u['quota_bytes'])-used),'password':unseal(u['portal_password_cipher']),'host':os.environ.get('VPN_HOST',''),'psk':os.environ.get('VPN_PSK','') if u['state'] in ('active','pending','expired','exhausted') else None,'protocol':'L2TP/IPsec'}
@app.patch('/api/users/{uid}')
def patch_user(uid:int,b:UserPatch,a=A):
    require(a,'admin')
    data=b.model_dump(exclude_unset=True)
    with connect() as c:
        row=user_row(c,a,uid,True)
        updates={}
        now=datetime.now(timezone.utc)
        for k,v in data.items():
            if k=='password':
                if not v: continue
                pw=valid_password(v)
                updates.update(password_hash=password_hash(pw),nt_hash=nt_hash(pw),portal_password_cipher=seal(pw))
                c.execute("DELETE FROM login_sessions WHERE role='customer' AND principal_id=%s",(uid,))
            elif k=='quota_gb':
                # Total allowance, not remaining allowance. Existing usage is retained.
                quota=None if v is None else round(v*GB)
                if quota!=row['quota_bytes']: updates['quota_bytes']=quota
            elif k=='expires_at':
                if v is None:
                    if row['activated_at'] is not None or row['expires_at'] is not None:
                        error(422,'An activated account must have an expiration date.')
                else:
                    if v!=row['expires_at']: updates['expires_at']=v
                    if row['activated_at'] is None:
                        updates['activated_at']=now
                        updates['start_mode']='immediate'
            elif k=='duration_days':
                if v is not None and row['activated_at'] is None and v!=row['duration_days']:
                    updates[k]=v
            elif k=='bound_ip':
                ip=limit_ip(v)
                if ip!=(str(row[k]) if row[k] else None): updates[k]=ip
            elif v is not None and v!=row[k]: updates[k]=v
        if updates:
            c.execute('UPDATE vpn_users SET '+','.join(k+'=%s' for k in updates)+' WHERE id=%s',[*updates.values(),uid])
            quota=updates.get('quota_bytes',row['quota_bytes'])
            expiry=updates.get('expires_at',row['expires_at'])
            blocked=(('quota_bytes' in updates and quota is not None and row['used_rx']+row['used_tx']>=quota)
                or ('expires_at' in updates and expiry is not None and expiry<=now))
            if blocked or any(k in updates for k in ('status','nt_hash','bound_ip','max_conn')):
                c.execute('UPDATE sessions SET disconnect_requested=true WHERE user_id=%s AND ended_at IS NULL',(uid,))
            audit(c,actor(a),'user.update',row['username'])
    return {'ok':True}
class Renew(BaseModel):
    days:int=Field(default=30,ge=1,le=3650); extra_gb:float=Field(default=0,ge=0,le=1000000)
@app.post('/api/users/{uid}/renew')
def renew(uid:int,b:Renew,a=A):
    require(a,'admin')
    with connect() as c:
        row=user_row(c,a,uid,True)
        days=b.days
        extra=int(b.extra_gb*GB)
        if row['activated_at'] is None:
            c.execute('UPDATE vpn_users SET duration_days=LEAST(duration_days+%s,3650),quota_bytes=CASE WHEN quota_bytes IS NULL THEN NULL ELSE quota_bytes+%s END WHERE id=%s',(days,extra or 0,uid))
        else:
            c.execute("UPDATE vpn_users SET expires_at=GREATEST(expires_at,now())+make_interval(days=>%s),quota_bytes=CASE WHEN quota_bytes IS NULL THEN NULL ELSE quota_bytes+%s END WHERE id=%s",(days,extra or 0,uid))
        c.execute('INSERT INTO notifications(user_id,kind,message,dedupe) VALUES (%s,%s,%s,%s)',(uid,'renewal','Extended account '+row['username'],'renew:'+secrets.token_hex(16)))
        audit(c,actor(a),'user.renew',row['username'])
    return {'ok':True}
@app.delete('/api/users/{uid}')
def archive(uid:int,a=A):
    require(a,'admin')
    with connect() as c:
        row=user_row(c,a,uid,True)
        c.execute("UPDATE vpn_users SET archived=true,status='disabled',portal_token_hash=NULL,portal_token_cipher=NULL,portal_password_cipher=NULL WHERE id=%s",(uid,))
        c.execute("UPDATE sessions SET disconnect_requested=true WHERE user_id=%s AND ended_at IS NULL",(uid,))
        c.execute("DELETE FROM login_sessions WHERE role='customer' AND principal_id=%s",(uid,))
        audit(c,actor(a),'user.archive',row['username'])
    return {'ok':True}
@app.get('/api/sessions')
def sessions(a=A,history:bool=False):
    s,p=scope(a)
    with connect() as c:
        return c.execute(f"""SELECT s.id,u.username,u.display_name,s.interface,host(s.peer_ip) AS peer_ip,host(s.vpn_ip) AS vpn_ip,s.started_at,s.ended_at,s.last_seen,s.rx,s.tx,s.disconnect_requested,s.end_reason
          FROM sessions s JOIN vpn_users u ON u.id=s.user_id WHERE {s} """+('' if history else "AND s.ended_at IS NULL AND s.last_seen>now()-interval '30 seconds' ")+'ORDER BY s.started_at DESC LIMIT 500',p).fetchall()
@app.post('/api/sessions/{sid}/disconnect')
def disconnect(sid:int,a=A):
    s,p=scope(a)
    with connect() as c:
        r=c.execute(f'UPDATE sessions s SET disconnect_requested=true FROM vpn_users u WHERE s.user_id=u.id AND s.id=%s AND s.ended_at IS NULL AND {s} RETURNING s.id',[sid,*p]).fetchone()
        if not r: error(404,'Active session not found.')
        audit(c,actor(a),'session.disconnect',str(sid))
    return {'ok':True}
@app.get('/api/dashboard')
def dashboard(a=A,period:Literal['day','week','month']='week'):
    s,p=scope(a); require(a,'admin')
    trunc='hour' if period=='day' else 'day'; count={'day':24,'week':7,'month':30}[period]; unit='hour' if period=='day' else 'day'
    with connect() as c:
        stats=c.execute(f"""SELECT count(*) AS total,
         count(*) FILTER(WHERE status='active' AND (expires_at IS NULL OR expires_at>now()) AND (quota_bytes IS NULL OR used_rx+used_tx<quota_bytes) AND (quota_rx_bytes IS NULL OR used_rx<quota_rx_bytes) AND (quota_tx_bytes IS NULL OR used_tx<quota_tx_bytes)) AS active,
         count(*) FILTER(WHERE status='active' AND expires_at<=now()) AS expired,
         count(*) FILTER(WHERE status='active' AND expires_at BETWEEN now() AND now()+interval '3 days') AS expiring,
         count(*) FILTER(WHERE status<>'active') AS inactive FROM vpn_users u WHERE NOT archived AND {s}""",p).fetchone()
        stats['online']=c.execute(f"SELECT count(DISTINCT u.id) AS n FROM sessions s JOIN vpn_users u ON u.id=s.user_id WHERE s.ended_at IS NULL AND s.last_seen>now()-interval '30 seconds' AND {s}",p).fetchone()['n']
        stats['connections']=c.execute(f"SELECT count(*) AS n FROM sessions s JOIN vpn_users u ON u.id=s.user_id WHERE s.ended_at IS NULL AND s.last_seen>now()-interval '30 seconds' AND {s}",p).fetchone()['n']
        series=c.execute(f"""WITH t AS(SELECT date_trunc('{trunc}',bucket) AS bucket,sum(rx)::bigint AS rx,sum(tx)::bigint AS tx FROM traffic_hourly h JOIN vpn_users u ON h.user_id=u.id WHERE {s} GROUP BY 1)
         SELECT g AS bucket,COALESCE(t.rx,0) AS rx,COALESCE(t.tx,0) AS tx FROM generate_series(date_trunc('{trunc}',now())-interval '{count-1} {unit}',date_trunc('{trunc}',now()),interval '1 {unit}') g LEFT JOIN t ON g=t.bucket ORDER BY g""",p).fetchall()
        metric=c.execute('SELECT updated_at,data FROM node_metrics WHERE id=1').fetchone() if a['role']=='admin' else None
        recent=c.execute(f'SELECT {USERCOLS} FROM vpn_users u WHERE NOT archived AND {s} ORDER BY created_at DESC LIMIT 6',p).fetchall()
        settings={x['key']:x['value'] for x in c.execute('SELECT * FROM settings')}
        return dict(stats=stats,traffic=series,metrics=metric,recent=recent,settings=settings,server=os.environ.get('VPN_HOST',''),now=datetime.now(timezone.utc))
@app.get('/api/export/users')
def export(a=A):
    require(a,'admin'); s,p=scope(a)
    with connect() as c:
        rows=c.execute(f'SELECT username,display_name,status,expires_at,quota_bytes,used_rx,used_tx FROM vpn_users u WHERE NOT archived AND {s} ORDER BY id',p).fetchall()
    def safe(v):
        v='' if v is None else str(v)
        return "'"+v if v.startswith(('=','+','-','@','\t','\r','\n')) else v
    out=io.StringIO(); w=csv.writer(out); w.writerow(['username','name','status','expires_at','quota_bytes','upload_bytes','download_bytes'])
    for row in rows: w.writerow([safe(v) for v in row.values()])
    return StreamingResponse(iter(['\ufeff'+out.getvalue()]),media_type='text/csv; charset=utf-8',headers={'Content-Disposition':'attachment; filename=users.csv'})
class PasswordChange(BaseModel):
    current:str; password:str
@app.post('/api/password')
def change_password(b:PasswordChange,request:Request,a=A):
    if not valid_admin_password(b.password): error(422,'Password must not be empty or contain control characters.')
    pw=b.password; table='operators'
    with connect() as c:
        u=c.execute(f'SELECT * FROM {table} WHERE id=%s FOR UPDATE',(a['id'],)).fetchone()
        if not verify_password(b.current,u['password_hash']): error(400,'Incorrect current password.')
        c.execute('UPDATE operators SET password_hash=%s WHERE id=%s',(password_hash(pw),a['id']))
        c.execute('DELETE FROM login_sessions WHERE principal_id=%s AND role=%s AND token_hash<>%s',(a['id'],a['role'],token_hash(request.cookies[COOKIE])))
        audit(c,actor(a),'password.change')
    return {'ok':True}
class TOTPConfirm(BaseModel):
    code:str=Field(max_length=8); password:str
@app.post('/api/2fa/setup')
def setup_totp(a=A):
    require(a,'admin')
    secret=totp_secret()
    with connect() as c:
        r=c.execute('SELECT totp_secret FROM operators WHERE id=%s FOR UPDATE',(a['id'],)).fetchone()
        if r['totp_secret']: error(409,'Disable existing two-factor authentication first.')
        c.execute('UPDATE operators SET pending_totp=%s WHERE id=%s',(secret,a['id']))
    return {'secret':secret,'issuer':'Ani VPN','account':a['username']}
@app.post('/api/2fa/enable')
@app.post('/api/2fa/disable')
def confirm_totp(b:TOTPConfirm,request:Request,a=A):
    require(a,'admin'); enable=request.url.path.endswith('enable')
    with connect() as c:
        r=c.execute('SELECT * FROM operators WHERE id=%s FOR UPDATE',(a['id'],)).fetchone()
        if not verify_password(b.password,r['password_hash']) or not verify_totp(r['pending_totp'] if enable else r['totp_secret'],b.code): error(400,'Invalid password or code.')
        c.execute('UPDATE operators SET totp_secret=%s,pending_totp=NULL WHERE id=%s',(r['pending_totp'] if enable else None,a['id']))
        c.execute('DELETE FROM login_sessions WHERE role=%s AND principal_id=%s AND token_hash<>%s',(a['role'],a['id'],token_hash(request.cookies[COOKIE])))
        audit(c,actor(a),'2fa.enable' if enable else '2fa.disable')
    return {'ok':True}
@app.get('/api/login-sessions')
def login_sessions(request:Request,a=A):
    with connect() as c:
        rows=c.execute('SELECT token_hash,created_at,expires_at FROM login_sessions WHERE role=%s AND principal_id=%s AND expires_at>now()',(a['role'],a['id'])).fetchall()
        return [dict(id=r['token_hash'],created_at=r['created_at'],expires_at=r['expires_at'],current=r['token_hash']==token_hash(request.cookies[COOKIE])) for r in rows]
@app.delete('/api/login-sessions/{sid}')
def revoke_login(sid:str,a=A):
    with connect() as c: c.execute('DELETE FROM login_sessions WHERE role=%s AND principal_id=%s AND token_hash=%s',(a['role'],a['id'],sid))
    return {'ok':True}
@app.get('/api/notifications')
def notifications(a=A):
    s,p=scope(a)
    with connect() as c:
        query='SELECT n.*,u.username FROM notifications n LEFT JOIN vpn_users u ON n.user_id=u.id ORDER BY n.id DESC LIMIT 100'
        return c.execute(query,p).fetchall()
@app.get('/api/audit')
def audits(a=A):
    require(a,'admin')
    with connect() as c: return c.execute('SELECT * FROM audit ORDER BY id DESC LIMIT 300').fetchall()
class SettingsIn(BaseModel):
    brand:str=Field(min_length=1,max_length=50); node_name:str=Field(min_length=1,max_length=80); country:str=Field(min_length=1,max_length=80)
@app.get('/api/settings')
def get_settings(a=A):
    require(a,'admin')
    with connect() as c:
        return {'settings':{x['key']:x['value'] for x in c.execute('SELECT * FROM settings')},'host':os.environ.get('VPN_HOST',''),'dns':os.environ.get('VPN_DNS',''),'pool':os.environ.get('VPN_POOL','10.77.0.0/24'),'radius':'127.0.0.1:1812','protocol':'L2TP/IPsec'}
@app.put('/api/settings')
def set_settings(b:SettingsIn,a=A):
    require(a,'admin')
    with connect() as c:
        for k,v in b.model_dump().items(): c.execute('INSERT INTO settings(key,value) VALUES (%s,%s) ON CONFLICT(key) DO UPDATE SET value=excluded.value',(k,v))
        audit(c,actor(a),'settings.update')
    return {'ok':True}
class TLSIn(BaseModel):
    cert_path:str=Field(max_length=250); key_path:str=Field(max_length=250)
@app.put('/api/settings/tls')
def request_tls(b:TLSIn,a=A):
    require(a,'admin')
    try:
        cert=validate_path(b.cert_path,'cert'); key=validate_path(b.key_path,'key')
    except ValueError as exc: error(422,str(exc))
    with connect() as c:
        c.execute("SELECT key FROM settings WHERE key='tls_request' FOR UPDATE")
        for k,v in {'tls_request':secrets.token_hex(16),'tls_cert_path':cert,'tls_key_path':key,'tls_status':'pending'}.items():
            c.execute('INSERT INTO settings(key,value) VALUES (%s,%s) ON CONFLICT(key) DO UPDATE SET value=excluded.value',(k,v))
        audit(c,actor(a),'tls.request')
    return {'ok':True,'status':'pending'}
@app.get('/api/health')
def health():
    with connect() as c: c.execute('SELECT 1')
    return {'status':'ok'}
@app.get('/')
def root(): return FileResponse(WEB/'index.html')
@app.get('/customer')
def customer_page(): return FileResponse(WEB/'customer.html')
app.mount('/assets',StaticFiles(directory=WEB),name='assets')
