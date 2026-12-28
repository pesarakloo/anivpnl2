import os, secrets, time, threading, ipaddress, csv, io
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Literal
from fastapi import FastAPI, Request, Response, Depends, HTTPException, Query
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from .db import connect, audit
from .security import password_hash, verify_password, nt_hash, make_password, token_hash, totp_secret, verify_totp

app=FastAPI(title="Ani VPN API",version="1.0",docs_url=None,redoc_url=None,openapi_url=None)
WEB=Path(__file__).resolve().parents[1]/'web'
GB=1024**3
COOKIE='anivpn_session'
DUMMY=password_hash(secrets.token_urlsafe(24))
attempts={}; attempt_lock=threading.Lock()
def error(code,msg): raise HTTPException(code,msg)
def require(a,*roles):
    if a['role'] not in roles: error(403,'دسترسی مجاز نیست')
def actor(a): return f"{a['role']}:{a['username']}"
def slug(v):
    import re
    if not re.fullmatch(r'[a-z0-9][a-z0-9._-]{2,47}',v): error(422,'نام کاربری باید ۳ تا ۴۸ کاراکتر انگلیسی کوچک، عدد یا ._- باشد')
    return v
def valid_password(v):
    if not 12<=len(v)<=128 or any(ord(x)<32 for x in v): error(422,'رمز باید حداقل ۱۲ و حداکثر ۱۲۸ کاراکتر باشد')
    return v
def limit_ip(v):
    if not v: return None
    try: return str(ipaddress.IPv4Address(v))
    except ValueError: error(422,'IP باید IPv4 معتبر باشد')
def scope(a,alias='u'):
    if a['role']=='admin': return 'TRUE',[]
    if a['role']=='reseller': return f'{alias}.reseller_id=%s',[a['id']]
    return f'{alias}.id=%s',[a['id']]
def user_row(c,a,uid,lock=False):
    s,p=scope(a)
    row=c.execute(f'SELECT u.* FROM vpn_users u WHERE u.id=%s AND NOT archived AND {s}'+(' FOR UPDATE' if lock else ''),[uid,*p]).fetchone()
    if not row: error(404,'کاربر یافت نشد')
    return row
def session_auth(request:Request):
    token=request.cookies.get(COOKIE,'')
    if not token or len(token)>100: error(401,'ابتدا وارد شوید')
    with connect() as c:
        ses=c.execute('SELECT * FROM login_sessions WHERE token_hash=%s AND expires_at>now()',(token_hash(token),)).fetchone()
        if not ses: error(401,'نشست منقضی شده')
        table='vpn_users' if ses['role']=='customer' else 'operators'
        item=c.execute(f'SELECT * FROM {table} WHERE id=%s',(ses['principal_id'],)).fetchone()
        if not item or (table=='operators' and (not item['active'] or item['role']!=ses['role'])) or (table=='vpn_users' and item['archived']): error(401,'حساب غیرفعال است')
        if request.method not in ('GET','HEAD','OPTIONS') and not secrets.compare_digest(request.headers.get('x-csrf-token',''),ses['csrf']): error(403,'CSRF نامعتبر')
        return dict(role=ses['role'],id=item['id'],username=item['username'],display_name=item['display_name'],csrf=ses['csrf'],credit=item.get('credit'),totp_enabled=bool(item.get('totp_secret')))
A=Depends(session_auth)
@app.middleware('http')
async def security_headers(request,call_next):
    response=await call_next(request)
    response.headers['X-Content-Type-Options']='nosniff'
    response.headers['X-Frame-Options']='DENY'
    response.headers['Referrer-Policy']='no-referrer'
    response.headers['Content-Security-Policy']="default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
    if request.url.path.startswith('/api'): response.headers['Cache-Control']='no-store'
    return response
class Login(BaseModel):
    username:str=Field(max_length=48); password:str=Field(max_length=128); kind:Literal['operator','customer']='operator'; code:str=Field(default='',max_length=8)
@app.post('/api/login')
def login(b:Login, request:Request,response:Response):
    if 'application/json' not in request.headers.get('content-type',''): error(415,'JSON required')
    ip=request.client.host if request.client else 'unknown'
    now=time.monotonic(); key=(ip,b.username.lower(),b.kind)
    with attempt_lock:
        if len(attempts)>5000:
            for k,(_,t) in list(attempts.items()):
                if now-t>900: attempts.pop(k,None)
            if len(attempts)>5000: error(429,'بعداً تلاش کنید')
        n,t=attempts.get(key,(0,now))
        if now-t>900: n,t=0,now
        if n>=8: error(429,'تلاش زیاد؛ ۱۵ دقیقه دیگر امتحان کنید')
        attempts[key]=(n+1,t)
    with connect() as c:
        table='operators' if b.kind=='operator' else 'vpn_users'
        item=c.execute(f'SELECT * FROM {table} WHERE username=%s',(b.username.lower(),)).fetchone()
        good=verify_password(b.password,item['password_hash'] if item else DUMMY)
        if not good or not item or not item.get('active',not item.get('archived',False)): error(401,'نام کاربری یا رمز اشتباه است')
        if b.kind=='operator' and item.get('totp_secret') and not verify_totp(item['totp_secret'],b.code): error(401,'کد دومرحله‌ای لازم یا نامعتبر است')
        role=item['role'] if b.kind=='operator' else 'customer'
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
USERCOLS="""u.id,u.username,u.display_name,u.status,u.plan_id,u.reseller_id,u.start_mode,u.duration_days,u.activated_at,u.expires_at,u.quota_bytes,u.quota_rx_bytes,u.quota_tx_bytes,u.used_rx,u.used_tx,u.max_conn,u.down_mbps,u.up_mbps,host(u.bound_ip) AS bound_ip,u.note,u.email,u.created_at,p.name AS plan_name,
 (SELECT count(*) FROM sessions s WHERE s.user_id=u.id AND s.ended_at IS NULL AND s.last_seen>now()-interval '30 seconds') AS online,
 CASE WHEN u.status<>'active' THEN u.status WHEN u.expires_at<=now() THEN 'expired' WHEN (u.quota_bytes IS NOT NULL AND u.used_rx+u.used_tx>=u.quota_bytes) OR (u.quota_rx_bytes IS NOT NULL AND u.used_rx>=u.quota_rx_bytes) OR (u.quota_tx_bytes IS NOT NULL AND u.used_tx>=u.quota_tx_bytes) THEN 'exhausted' WHEN u.expires_at IS NULL THEN 'pending' ELSE 'active' END AS state"""
@app.get('/api/users')
def users(a=A,q:str=Query('',max_length=80),state:str='',limit:int=Query(1000,ge=1,le=1000),offset:int=Query(0,ge=0)):
    require(a,'admin','reseller')
    s,p=scope(a)
    with connect() as c:
        sub=f'SELECT {USERCOLS} FROM vpn_users u LEFT JOIN plans p ON p.id=u.plan_id WHERE NOT u.archived AND {s} AND (u.username ILIKE %s OR u.display_name ILIKE %s)'
        return c.execute(f"SELECT * FROM ({sub}) x WHERE (%s='' OR x.state=%s) ORDER BY created_at DESC LIMIT %s OFFSET %s",[*p,'%'+q+'%','%'+q+'%',state,state,limit,offset]).fetchall()
class UserIn(BaseModel):
    username:str=Field(min_length=3,max_length=48)
    display_name:str=Field(default='',max_length=100); password:str|None=Field(default=None,max_length=128)
    plan_id:int|None=None; duration_days:int=Field(default=30,ge=1,le=3650)
    quota_gb:float|None=Field(default=None,ge=0.01,le=1000000); quota_rx_gb:float|None=Field(default=None,ge=0.01,le=1000000); quota_tx_gb:float|None=Field(default=None,ge=0.01,le=1000000); max_conn:int=Field(default=1,ge=1,le=32)
    down_mbps:int=Field(default=0,ge=0,le=10000); up_mbps:int=Field(default=0,ge=0,le=10000)
    start_mode:Literal['immediate','first']='immediate'; bound_ip:str|None=Field(default=None,max_length=45)
    note:str=Field(default='',max_length=2000); email:str=Field(default='',max_length=254)
class UserPatch(BaseModel):
    display_name:str|None=Field(default=None,max_length=100); status:Literal['active','suspended','disabled']|None=None
    password:str|None=Field(default=None,max_length=128); max_conn:int|None=Field(default=None,ge=1,le=32)
    down_mbps:int|None=Field(default=None,ge=0,le=10000); up_mbps:int|None=Field(default=None,ge=0,le=10000)
    bound_ip:str|None=Field(default=None,max_length=45); note:str|None=Field(default=None,max_length=2000)
    email:str|None=Field(default=None,max_length=254)
    quota_rx_gb:float|None=Field(default=None,ge=0.01,le=1000000); quota_tx_gb:float|None=Field(default=None,ge=0.01,le=1000000)
def charge(c,a,plan,description,check_cap=False):
    if a['role']!='reseller': return
    op=c.execute('SELECT * FROM operators WHERE id=%s FOR UPDATE',(a['id'],)).fetchone()
    if not plan or not plan['enabled']: error(422,'نماینده باید بسته فعال انتخاب کند')
    if not op['active']: error(403,'نماینده غیرفعال')
    if check_cap and c.execute('SELECT count(*) AS n FROM vpn_users WHERE reseller_id=%s AND NOT archived',(a['id'],)).fetchone()['n']>=op['user_limit']: error(409,'سقف تعداد کاربران تکمیل شده')
    price=(plan['price']*(100-op['discount_pct'])+99)//100
    if op['credit']<price: error(409,'اعتبار نمایندگی کافی نیست')
    c.execute('UPDATE operators SET credit=credit-%s WHERE id=%s',(price,a['id']))
    c.execute('INSERT INTO ledger(reseller_id,amount,description) VALUES (%s,%s,%s)',(a['id'],-price,description))
@app.post('/api/users')
def create_user(b:UserIn,a=A):
    require(a,'admin','reseller'); name=slug(b.username); pw=valid_password(b.password or make_password())
    from psycopg.errors import UniqueViolation
    with connect() as c:
        plan=c.execute('SELECT * FROM plans WHERE id=%s AND enabled',(b.plan_id,)).fetchone() if b.plan_id else None
        if b.plan_id and not plan: error(404,'بسته یافت نشد')
        charge(c,a,plan,'ایجاد '+name,True)
        v=plan or {'days':b.duration_days,'quota_bytes':int(b.quota_gb*GB) if b.quota_gb else None,'max_conn':b.max_conn,'down_mbps':b.down_mbps,'up_mbps':b.up_mbps}
        now=datetime.now(timezone.utc) if b.start_mode=='immediate' else None
        try:
            row=c.execute("""INSERT INTO vpn_users(username,display_name,password_hash,nt_hash,plan_id,reseller_id,start_mode,duration_days,activated_at,expires_at,quota_bytes,max_conn,down_mbps,up_mbps,bound_ip,note,email)
              VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",(name,b.display_name or name,password_hash(pw),nt_hash(pw),b.plan_id,a['id'] if a['role']=='reseller' else None,b.start_mode,v['days'],now,now+timedelta(days=v['days']) if now else None,v['quota_bytes'],v['max_conn'],v['down_mbps'],v['up_mbps'],limit_ip(b.bound_ip),b.note,b.email)).fetchone()
        except UniqueViolation: error(409,'نام کاربری تکراری است')
        if a['role']=='admin':
            c.execute('UPDATE vpn_users SET quota_rx_bytes=%s,quota_tx_bytes=%s WHERE id=%s',(int(b.quota_rx_gb*GB) if b.quota_rx_gb else None,int(b.quota_tx_gb*GB) if b.quota_tx_gb else None,row['id']))
        c.execute('INSERT INTO notifications(user_id,kind,message,dedupe) VALUES (%s,%s,%s,%s)',(row['id'],'created','اشتراک '+name+' ایجاد شد.','created:'+str(row['id'])))
        audit(c,actor(a),'user.create',name)
        return {'id':row['id'],'username':name,'password':pw}
@app.patch('/api/users/{uid}')
def patch_user(uid:int,b:UserPatch,a=A):
    require(a,'admin','reseller')
    data=b.model_dump(exclude_unset=True)
    with connect() as c:
        row=user_row(c,a,uid,True)
        if a['role']=='reseller' and any(x in data for x in ['max_conn','down_mbps','up_mbps','quota_rx_gb','quota_tx_gb']): error(403,'محدودیت بسته فقط توسط مدیر تغییر می‌کند')
        updates={}
        for k,v in data.items():
            if k=='password' and v:
                pw=valid_password(v); updates.update(password_hash=password_hash(pw),nt_hash=nt_hash(pw))
                c.execute("DELETE FROM login_sessions WHERE role='customer' AND principal_id=%s",(uid,))
            elif k=='bound_ip': updates[k]=limit_ip(v)
            elif k in ('quota_rx_gb','quota_tx_gb'): updates[k.replace('_gb','_bytes')]=int(v*GB) if v else None
            elif v is not None: updates[k]=v
        if updates:
            c.execute('UPDATE vpn_users SET '+','.join(k+'=%s' for k in updates)+' WHERE id=%s',[*updates.values(),uid])
            if any(k in updates for k in ('status','nt_hash','bound_ip','max_conn')): c.execute('UPDATE sessions SET disconnect_requested=true WHERE user_id=%s AND ended_at IS NULL',(uid,))
            audit(c,actor(a),'user.update',row['username'])
    return {'ok':True}
class Renew(BaseModel):
    days:int=Field(default=30,ge=1,le=3650); extra_gb:float=Field(default=0,ge=0,le=1000000)
@app.post('/api/users/{uid}/renew')
def renew(uid:int,b:Renew,a=A):
    require(a,'admin','reseller')
    with connect() as c:
        row=user_row(c,a,uid,True)
        plan=c.execute('SELECT * FROM plans WHERE id=%s',(row['plan_id'],)).fetchone() if row['plan_id'] else None
        charge(c,a,plan,'تمدید '+row['username'])
        days=plan['days'] if a['role']=='reseller' else b.days
        extra=plan['quota_bytes'] if a['role']=='reseller' else int(b.extra_gb*GB)
        if row['activated_at'] is None:
            c.execute('UPDATE vpn_users SET duration_days=LEAST(duration_days+%s,3650),quota_bytes=CASE WHEN quota_bytes IS NULL THEN NULL ELSE quota_bytes+%s END WHERE id=%s',(days,extra or 0,uid))
        else:
            c.execute("UPDATE vpn_users SET expires_at=GREATEST(expires_at,now())+make_interval(days=>%s),quota_bytes=CASE WHEN quota_bytes IS NULL THEN NULL ELSE quota_bytes+%s END WHERE id=%s",(days,extra or 0,uid))
        c.execute('INSERT INTO notifications(user_id,kind,message,dedupe) VALUES (%s,%s,%s,%s)',(uid,'renewal','اشتراک '+row['username']+' تمدید شد.','renew:'+secrets.token_hex(16)))
        audit(c,actor(a),'user.renew',row['username'])
    return {'ok':True}
@app.delete('/api/users/{uid}')
def archive(uid:int,a=A):
    require(a,'admin','reseller')
    with connect() as c:
        row=user_row(c,a,uid,True)
        c.execute("UPDATE vpn_users SET archived=true,status='disabled' WHERE id=%s",(uid,))
        c.execute("UPDATE sessions SET disconnect_requested=true WHERE user_id=%s AND ended_at IS NULL",(uid,))
        c.execute("DELETE FROM login_sessions WHERE role='customer' AND principal_id=%s",(uid,))
        audit(c,actor(a),'user.archive',row['username'])
    return {'ok':True}
class PlanIn(BaseModel):
    name:str=Field(min_length=1,max_length=100); days:int=Field(ge=1,le=3650)
    quota_gb:float|None=Field(default=None,gt=0,le=1000000); price:int=Field(default=0,ge=0,le=1000000000000)
    max_conn:int=Field(default=1,ge=1,le=32); down_mbps:int=Field(default=0,ge=0,le=10000); up_mbps:int=Field(default=0,ge=0,le=10000); enabled:bool=True
@app.get('/api/plans')
def plans(a=A):
    with connect() as c: return c.execute('SELECT * FROM plans '+('' if a['role']=='admin' else 'WHERE enabled ')+'ORDER BY id').fetchall()
@app.post('/api/plans')
@app.put('/api/plans/{pid}')
def save_plan(b:PlanIn,pid:int|None=None,a=A):
    require(a,'admin')
    vals=(b.name,b.days,int(b.quota_gb*GB) if b.quota_gb else None,b.price,b.max_conn,b.down_mbps,b.up_mbps,b.enabled)
    with connect() as c:
        if pid:
            r=c.execute('UPDATE plans SET name=%s,days=%s,quota_bytes=%s,price=%s,max_conn=%s,down_mbps=%s,up_mbps=%s,enabled=%s WHERE id=%s RETURNING id',(*vals,pid)).fetchone()
        else:
            r=c.execute('INSERT INTO plans(name,days,quota_bytes,price,max_conn,down_mbps,up_mbps,enabled) VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id',vals).fetchone()
        if not r: error(404,'بسته یافت نشد')
        audit(c,actor(a),'plan.save',b.name)
    return r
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
        if not r: error(404,'نشست فعال یافت نشد')
        audit(c,actor(a),'session.disconnect',str(sid))
    return {'ok':True}
@app.get('/api/dashboard')
def dashboard(a=A,period:Literal['day','week','month']='week'):
    s,p=scope(a); require(a,'admin','reseller')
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
        recent=c.execute(f'SELECT {USERCOLS} FROM vpn_users u LEFT JOIN plans p ON p.id=u.plan_id WHERE NOT archived AND {s} ORDER BY created_at DESC LIMIT 6',p).fetchall()
        settings={x['key']:x['value'] for x in c.execute('SELECT * FROM settings')}
        return dict(stats=stats,traffic=series,metrics=metric,recent=recent,settings=settings,server=os.environ.get('VPN_HOST',''),now=datetime.now(timezone.utc))
@app.get('/api/export/users')
def export(a=A):
    require(a,'admin','reseller'); s,p=scope(a)
    with connect() as c:
        rows=c.execute(f'SELECT username,display_name,status,expires_at,quota_bytes,used_rx,used_tx FROM vpn_users u WHERE NOT archived AND {s} ORDER BY id',p).fetchall()
    def safe(v):
        v='' if v is None else str(v)
        return "'"+v if v.startswith(('=','+','-','@','\t','\r','\n')) else v
    out=io.StringIO(); w=csv.writer(out); w.writerow(['username','name','status','expires_at','quota_bytes','upload_bytes','download_bytes'])
    for row in rows: w.writerow([safe(v) for v in row.values()])
    return StreamingResponse(iter(['\ufeff'+out.getvalue()]),media_type='text/csv; charset=utf-8',headers={'Content-Disposition':'attachment; filename=users.csv'})
class ResellerIn(BaseModel):
    username:str=Field(max_length=48); display_name:str=Field(max_length=100); password:str|None=Field(default=None,max_length=128)
    credit:int=Field(default=0,ge=0,le=1000000000000); user_limit:int=Field(default=100,ge=0,le=100000); discount_pct:int=Field(default=0,ge=0,le=100)
class ResellerPatch(BaseModel):
    display_name:str|None=Field(default=None,max_length=100); active:bool|None=None; user_limit:int|None=Field(default=None,ge=0,le=100000)
    discount_pct:int|None=Field(default=None,ge=0,le=100); credit_delta:int=Field(default=0,ge=-1000000000000,le=1000000000000)
@app.get('/api/resellers')
def resellers(a=A):
    require(a,'admin')
    with connect() as c:
        return c.execute("""SELECT o.id,o.username,o.display_name,o.active,o.credit,o.user_limit,o.discount_pct,o.created_at,
         (SELECT count(*) FROM vpn_users u WHERE u.reseller_id=o.id AND NOT u.archived) AS users
         FROM operators o WHERE o.role='reseller' ORDER BY o.id DESC""").fetchall()
@app.post('/api/resellers')
def create_reseller(b:ResellerIn,a=A):
    require(a,'admin'); pw=valid_password(b.password or make_password()); username=slug(b.username)
    from psycopg.errors import UniqueViolation
    with connect() as c:
        try: r=c.execute("INSERT INTO operators(username,password_hash,role,display_name,credit,user_limit,discount_pct) VALUES (%s,%s,'reseller',%s,%s,%s,%s) RETURNING id",(username,password_hash(pw),b.display_name,b.credit,b.user_limit,b.discount_pct)).fetchone()
        except UniqueViolation: error(409,'نام تکراری')
        if b.credit: c.execute('INSERT INTO ledger(reseller_id,amount,description) VALUES (%s,%s,%s)',(r['id'],b.credit,'اعتبار اولیه'))
        audit(c,actor(a),'reseller.create',username)
    return {'id':r['id'],'username':username,'password':pw}
@app.patch('/api/resellers/{rid}')
def patch_reseller(rid:int,b:ResellerPatch,a=A):
    require(a,'admin')
    with connect() as c:
        r=c.execute("SELECT * FROM operators WHERE id=%s AND role='reseller' FOR UPDATE",(rid,)).fetchone()
        if not r: error(404,'نماینده یافت نشد')
        if r['credit']+b.credit_delta<0: error(409,'اعتبار منفی مجاز نیست')
        c.execute('UPDATE operators SET display_name=COALESCE(%s,display_name),active=COALESCE(%s,active),user_limit=COALESCE(%s,user_limit),discount_pct=COALESCE(%s,discount_pct),credit=credit+%s WHERE id=%s',(b.display_name,b.active,b.user_limit,b.discount_pct,b.credit_delta,rid))
        if b.credit_delta: c.execute('INSERT INTO ledger(reseller_id,amount,description) VALUES (%s,%s,%s)',(rid,b.credit_delta,'تنظیم اعتبار توسط مدیر'))
        audit(c,actor(a),'reseller.update',r['username'])
    return {'ok':True}
@app.get('/api/ledger')
def ledger(a=A):
    require(a,'admin','reseller')
    with connect() as c:
        return c.execute("SELECT l.*,o.username FROM ledger l JOIN operators o ON o.id=l.reseller_id "+('' if a['role']=='admin' else 'WHERE l.reseller_id=%s ')+'ORDER BY l.id DESC LIMIT 300',[] if a['role']=='admin' else [a['id']]).fetchall()
@app.get('/api/customer')
def customer(a=A):
    require(a,'customer')
    with connect() as c:
        u=c.execute(f'SELECT {USERCOLS} FROM vpn_users u LEFT JOIN plans p ON p.id=u.plan_id WHERE u.id=%s',(a['id'],)).fetchone()
    return {'user':u,'host':os.environ.get('VPN_HOST',''),'psk':os.environ.get('VPN_PSK','') if u['state'] in ('active','pending') else '', 'protocol':'L2TP/IPsec','dns':os.environ.get('VPN_DNS','1.1.1.1,9.9.9.9')}
class PasswordChange(BaseModel):
    current:str=Field(max_length=128); password:str=Field(max_length=128)
@app.post('/api/password')
def change_password(b:PasswordChange,request:Request,a=A):
    pw=valid_password(b.password); table='vpn_users' if a['role']=='customer' else 'operators'
    with connect() as c:
        u=c.execute(f'SELECT * FROM {table} WHERE id=%s FOR UPDATE',(a['id'],)).fetchone()
        if not verify_password(b.current,u['password_hash']): error(400,'رمز فعلی نادرست')
        if a['role']=='customer':
            c.execute('UPDATE vpn_users SET password_hash=%s,nt_hash=%s WHERE id=%s',(password_hash(pw),nt_hash(pw),a['id']))
            c.execute('UPDATE sessions SET disconnect_requested=true WHERE user_id=%s AND ended_at IS NULL',(a['id'],))
        else: c.execute('UPDATE operators SET password_hash=%s WHERE id=%s',(password_hash(pw),a['id']))
        c.execute('DELETE FROM login_sessions WHERE principal_id=%s AND role=%s AND token_hash<>%s',(a['id'],a['role'],token_hash(request.cookies[COOKIE])))
        audit(c,actor(a),'password.change')
    return {'ok':True}
class TOTPConfirm(BaseModel):
    code:str=Field(max_length=8); password:str=Field(max_length=128)
@app.post('/api/2fa/setup')
def setup_totp(a=A):
    require(a,'admin','reseller')
    secret=totp_secret()
    with connect() as c:
        r=c.execute('SELECT totp_secret FROM operators WHERE id=%s FOR UPDATE',(a['id'],)).fetchone()
        if r['totp_secret']: error(409,'ابتدا ۲FA فعال را غیرفعال کنید')
        c.execute('UPDATE operators SET pending_totp=%s WHERE id=%s',(secret,a['id']))
    return {'secret':secret,'issuer':'Ani VPN','account':a['username']}
@app.post('/api/2fa/enable')
@app.post('/api/2fa/disable')
def confirm_totp(b:TOTPConfirm,request:Request,a=A):
    require(a,'admin','reseller'); enable=request.url.path.endswith('enable')
    with connect() as c:
        r=c.execute('SELECT * FROM operators WHERE id=%s FOR UPDATE',(a['id'],)).fetchone()
        if not verify_password(b.password,r['password_hash']) or not verify_totp(r['pending_totp'] if enable else r['totp_secret'],b.code): error(400,'رمز یا کد نامعتبر')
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
class TicketIn(BaseModel):
    subject:str=Field(min_length=1,max_length=150); body:str=Field(min_length=1,max_length=5000)
class MessageIn(BaseModel):
    body:str=Field(min_length=1,max_length=5000)
@app.get('/api/tickets')
def tickets(a=A):
    s,p=scope(a)
    with connect() as c:
        return c.execute(f'SELECT t.*,u.username FROM tickets t JOIN vpn_users u ON u.id=t.user_id WHERE {s} ORDER BY t.id DESC LIMIT 300',p).fetchall()
@app.post('/api/tickets')
def create_ticket(b:TicketIn,a=A):
    require(a,'customer')
    with connect() as c:
        r=c.execute('INSERT INTO tickets(user_id,subject) VALUES (%s,%s) RETURNING id',(a['id'],b.subject)).fetchone()
        c.execute('INSERT INTO ticket_messages(ticket_id,author,body) VALUES (%s,%s,%s)',(r['id'],a['username'],b.body))
    return r
def get_ticket(c,a,tid):
    s,p=scope(a)
    t=c.execute(f'SELECT t.*,u.username FROM tickets t JOIN vpn_users u ON u.id=t.user_id WHERE t.id=%s AND {s}',[tid,*p]).fetchone()
    if not t: error(404,'تیکت یافت نشد')
    return t
@app.get('/api/tickets/{tid}')
def ticket(tid:int,a=A):
    with connect() as c: return {'ticket':get_ticket(c,a,tid),'messages':c.execute('SELECT author,body,created_at FROM ticket_messages WHERE ticket_id=%s ORDER BY id',(tid,)).fetchall()}
@app.post('/api/tickets/{tid}')
def reply(tid:int,b:MessageIn,a=A):
    with connect() as c:
        t=get_ticket(c,a,tid)
        if t['status']=='closed': error(409,'تیکت بسته شده')
        c.execute('INSERT INTO ticket_messages(ticket_id,author,body) VALUES (%s,%s,%s)',(tid,a['username'],b.body))
    return {'ok':True}
@app.post('/api/tickets/{tid}/close')
def close_ticket(tid:int,a=A):
    with connect() as c:
        get_ticket(c,a,tid); c.execute("UPDATE tickets SET status='closed' WHERE id=%s",(tid,))
    return {'ok':True}
@app.get('/api/notifications')
def notifications(a=A):
    s,p=scope(a)
    with connect() as c:
        query='SELECT n.* FROM notifications n LEFT JOIN vpn_users u ON n.user_id=u.id WHERE '+(f'({s})' if a['role']!='admin' else 'TRUE')+' ORDER BY n.id DESC LIMIT 100'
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
@app.get('/api/health')
def health():
    with connect() as c: c.execute('SELECT 1')
    return {'status':'ok'}
@app.get('/')
def root(): return FileResponse(WEB/'index.html')
app.mount('/assets',StaticFiles(directory=WEB),name='assets')
