"""Root-only PPP lifecycle adapter and gateway monitor. DB inputs are never shell commands."""
import os, sys, re, json, time, signal, shutil, ipaddress, subprocess, logging
from pathlib import Path
from datetime import datetime,timezone,timedelta
from .db import connect
from psycopg.types.json import Jsonb
logging.basicConfig(level=logging.INFO,format='%(asctime)s %(levelname)s %(message)s')
log=logging.getLogger('anivpn-agent')
POOL=ipaddress.ip_network(os.environ.get('VPN_POOL','10.77.0.0/24'))
BOOT=Path('/proc/sys/kernel/random/boot_id').read_text().strip()
def run(*args,check=True):
    return subprocess.run(args,check=check,timeout=8,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
def identity(pid):
    try:
        if not 1<int(pid)<2**31 or Path(f'/proc/{pid}/comm').read_text().strip()!='pppd': return None
        return Path(f'/proc/{pid}/stat').read_text().rsplit(')',1)[1].split()[19]
    except (OSError,ValueError,IndexError): return None
def valid_iface(iface): return bool(re.fullmatch(r'ppp[0-9]{1,6}',iface or ''))
def valid_ip(ip):
    try: return ipaddress.IPv4Address(str(ip)) in POOL
    except ValueError: return False
def active_process(s):
    if s['boot_id']!=BOOT or not valid_iface(s['interface']) or not valid_ip(s['vpn_ip']): return False
    if identity(s['pid'])!=s['pid_start']: return False
    try: return int(Path(f"/run/{s['interface']}.pid").read_text().split()[0])==s['pid']
    except (OSError,ValueError,IndexError): return False
def terminate(s):
    if active_process(s):
        try: os.kill(s['pid'],signal.SIGTERM)
        except ProcessLookupError: pass
def grant(s,allow=True):
    if valid_iface(s['interface']) and valid_ip(s['vpn_ip']):
        entry=f"{s['vpn_ip']},{s['interface']}"
        if allow: run('/usr/sbin/ipset','add','anivpn_active',entry,'timeout','20','-exist')
        else: run('/usr/sbin/ipset','del','anivpn_active',entry,'-exist',check=False)
def counters(iface):
    try:
        return tuple(int(Path(f'/sys/class/net/{iface}/statistics/{k}_bytes').read_text()) for k in ('rx','tx'))
    except (OSError,ValueError): return None
def shape(iface,down,up):
    if not valid_iface(iface) or not all(isinstance(v,int) and 0<=v<=10000 for v in (down,up)): raise ValueError('invalid shaping values')
    run('/usr/sbin/tc','qdisc','del','dev',iface,'root',check=False)
    run('/usr/sbin/tc','qdisc','del','dev',iface,'ingress',check=False)
    if down: run('/usr/sbin/tc','qdisc','replace','dev',iface,'root','tbf','rate',f'{down}mbit','burst','64kb','latency','100ms')
    if up:
        run('/usr/sbin/tc','qdisc','add','dev',iface,'handle','ffff:','ingress')
        run('/usr/sbin/tc','filter','add','dev',iface,'parent','ffff:','protocol','ip','prio','1','u32','match','u32','0','0','police','rate',f'{up}mbit','burst','64kb','drop','flowid',':1')
def reason(u):
    if u['archived'] or u['status']!='active': return 'account_disabled'
    if u['expires_at'] and u['expires_at']<=datetime.now(timezone.utc): return 'expired'
    if u['quota_bytes'] is not None and u['used_rx']+u['used_tx']>=u['quota_bytes']: return 'quota_exhausted'
    if u['quota_rx_bytes'] is not None and u['used_rx']>=u['quota_rx_bytes']: return 'upload_quota'
    if u['quota_tx_bytes'] is not None and u['used_tx']>=u['quota_tx_bytes']: return 'download_quota'
    return None
def record(c,s,u,rx,tx):
    rx=max(s['rx'],rx); tx=max(s['tx'],tx)
    dr,dt=rx-s['rx'],tx-s['tx']
    if dr or dt:
        c.execute('UPDATE vpn_users SET used_rx=used_rx+%s,used_tx=used_tx+%s WHERE id=%s',(dr,dt,u['id']))
        c.execute("INSERT INTO traffic_hourly(user_id,bucket,rx,tx) VALUES (%s,date_trunc('hour',now()),%s,%s) ON CONFLICT(user_id,bucket) DO UPDATE SET rx=traffic_hourly.rx+excluded.rx,tx=traffic_hourly.tx+excluded.tx",(u['id'],dr,dt))
        u['used_rx']+=dr; u['used_tx']+=dt
    c.execute('UPDATE sessions SET rx=%s,tx=%s,last_seen=now() WHERE id=%s',(rx,tx,s['id']))
def end(c,s,why):
    c.execute('UPDATE sessions SET ended_at=COALESCE(ended_at,now()),end_reason=COALESCE(end_reason,%s) WHERE id=%s',(why,s['id']))
def envarg(key,position):
    return os.environ.get(key) or (sys.argv[position] if len(sys.argv)>position else '')
def hook_data():
    iface=os.environ.get('IFNAME') or envarg('PPP_IFACE',2); remote=os.environ.get('IPREMOTE') or envarg('PPP_REMOTE',6); peer=envarg('PPP_IPPARAM',7)
    if not valid_iface(iface) or not valid_ip(remote): raise ValueError('unexpected interface/IP')
    pidstr=os.environ.get('PPPD_PID') or Path(f'/run/{iface}.pid').read_text().split()[0]
    pid=int(pidstr); start=identity(pid)
    if not start: raise ValueError('not a PPP daemon')
    # xl2tpd pass peer uses ipparam: public IPv4 as seen by xl2tpd.
    try: peer=str(ipaddress.IPv4Address(peer))
    except ValueError: peer=None
    return dict(interface=iface,vpn_ip=remote,peer_ip=peer,pid=pid,pid_start=start,boot_id=BOOT)
def up():
    s=hook_data()
    try:
        grant(s,False)
        username=os.environ.get('PEERNAME','')
        if not re.fullmatch(r'[a-z0-9][a-z0-9._-]{2,47}',username): raise ValueError('unknown PPP identity')
        with connect() as c:
            u=c.execute('SELECT * FROM vpn_users WHERE username=%s FOR UPDATE',(username,)).fetchone()
            if not u or reason(u): raise ValueError('VPN account unavailable')
            if u['bound_ip'] and (not s['peer_ip'] or str(u['bound_ip'])!=s['peer_ip']): raise ValueError('source IP blocked')
            # Serialize admissions per user, including simultaneous Access-Accepts.
            old=c.execute('SELECT * FROM sessions WHERE interface=%s AND ended_at IS NULL FOR UPDATE',(s['interface'],)).fetchall()
            for item in old:
                if active_process(item): raise ValueError('duplicate PPP interface')
                end(c,item,'stale')
            count=c.execute('SELECT count(*) AS n FROM sessions WHERE user_id=%s AND ended_at IS NULL',(u['id'],)).fetchone()['n']
            if count>=u['max_conn']: raise ValueError('connection limit')
            shape(s['interface'],u['down_mbps'],u['up_mbps'])
            c.execute("""INSERT INTO sessions(user_id,interface,pid,pid_start,boot_id,peer_ip,vpn_ip,applied_down,applied_up)
             VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)""",(u['id'],s['interface'],s['pid'],s['pid_start'],BOOT,s['peer_ip'],s['vpn_ip'],u['down_mbps'],u['up_mbps']))
            if u['activated_at'] is None:
                c.execute("UPDATE vpn_users SET activated_at=now(),expires_at=now()+make_interval(days=>duration_days) WHERE id=%s",(u['id'],))
            c.commit()
        grant(s,True)
        log.info('PPP admitted %s %s',username,s['interface'])
    except Exception:
        log.exception('PPP admission refused')
        try: grant(s,False)
        finally: terminate(s)
        raise
def down():
    s=hook_data()
    try: grant(s,False)
    finally:
        with connect() as c:
            item=c.execute('SELECT id,user_id FROM sessions WHERE interface=%s AND pid=%s AND pid_start=%s AND boot_id=%s ORDER BY id DESC LIMIT 1',(s['interface'],s['pid'],s['pid_start'],BOOT)).fetchone()
            if not item: return
            u=c.execute('SELECT * FROM vpn_users WHERE id=%s FOR UPDATE',(item['user_id'],)).fetchone()
            item=c.execute('SELECT * FROM sessions WHERE id=%s FOR UPDATE',(item['id'],)).fetchone()
            rx,tx=counters(s['interface']) or (item['rx'],item['tx'])
            for k,default in [('BYTES_RCVD',rx),('BYTES_SENT',tx)]:
                try:
                    v=int(os.environ.get(k,'0'))
                    if k=='BYTES_RCVD': rx=max(rx,v)
                    else: tx=max(tx,v)
                except ValueError: pass
            record(c,item,u,rx,tx); end(c,item,'peer_disconnected')
def monitor_session(id,uid):
    with connect() as c:
        u=c.execute('SELECT * FROM vpn_users WHERE id=%s FOR UPDATE',(uid,)).fetchone()
        s=c.execute('SELECT * FROM sessions WHERE id=%s AND ended_at IS NULL FOR UPDATE',(id,)).fetchone()
        if not s: return
        if not active_process(s):
            grant(s,False); end(c,s,'stale'); return
        counts=counters(s['interface'])
        if counts is None:
            grant(s,False); terminate(s); end(c,s,'no_interface'); return
        record(c,s,u,*counts)
        why=reason(u) or ('manual_disconnect' if s['disconnect_requested'] else None)
        if u['bound_ip'] and str(u['bound_ip'])!=str(s['peer_ip']): why='source_ip_changed'
        if why:
            grant(s,False); terminate(s); end(c,s,why); return
        if (s['applied_down'],s['applied_up'])!=(u['down_mbps'],u['up_mbps']):
            grant(s,False)
            try: shape(s['interface'],u['down_mbps'],u['up_mbps'])
            except Exception:
                terminate(s); end(c,s,'shaping_error'); return
            c.execute('UPDATE sessions SET applied_down=%s,applied_up=%s WHERE id=%s',(u['down_mbps'],u['up_mbps'],id))
        c.commit()
        grant(s,True)
def cpu_sample():
    vals=list(map(int,Path('/proc/stat').read_text().splitlines()[0].split()[1:9])); return sum(vals),vals[3]+vals[4]
def network_sample():
    iface=os.environ.get('VPN_WAN','')
    if not re.fullmatch(r'[a-zA-Z0-9_.:-]{1,15}',iface): return (0,0)
    return counters(iface) or (0,0)
def metrics(prev_cpu,prev_net,prev_time):
    cur=cpu_sample(); net=network_sample(); now=time.monotonic(); diff=cur[0]-prev_cpu[0]; elapsed=max(now-prev_time,.1)
    cpu=max(0,min(100,round((1-(cur[1]-prev_cpu[1])/diff)*100,1))) if diff>0 else 0
    mem={x.split(':')[0]:int(x.split()[1]) for x in Path('/proc/meminfo').read_text().splitlines() if x.split()[0].rstrip(':') in ('MemTotal','MemAvailable')}
    ram=round((1-mem['MemAvailable']/mem['MemTotal'])*100,1)
    disk=shutil.disk_usage('/')
    svc={k:run('/usr/bin/systemctl','is-active',v,check=False).stdout.strip()=='active' for k,v in [('ipsec','strongswan-starter'),('l2tp','xl2tpd'),('radius','freeradius'),('database','postgresql')]}
    data={'cpu':cpu,'ram':ram,'disk':round(disk.used/disk.total*100,1),'ram_total':mem['MemTotal']*1024,'disk_total':disk.total,
          'rx_bps':max(0,(net[0]-prev_net[0])*8/elapsed),'tx_bps':max(0,(net[1]-prev_net[1])*8/elapsed),'services':svc,'uptime_seconds':float(Path('/proc/uptime').read_text().split()[0])}
    with connect() as c:
        c.execute('INSERT INTO node_metrics(id,updated_at,data) VALUES (1,now(),%s) ON CONFLICT(id) DO UPDATE SET updated_at=excluded.updated_at,data=excluded.data',(Jsonb(data),))
        c.execute("""INSERT INTO notifications(user_id,kind,message,dedupe)
          SELECT id,'expiry','اشتراک کاربر '||username||' تا ۳ روز دیگر یا زودتر منقضی می‌شود.','expiry:'||id||':'||extract(epoch from expires_at)::bigint FROM vpn_users WHERE NOT archived AND status='active' AND expires_at BETWEEN now() AND now()+interval '3 days' ON CONFLICT(dedupe) DO NOTHING""")
        c.execute("""INSERT INTO notifications(user_id,kind,message,dedupe)
          SELECT id,'quota','بیش از ۹۰ درصد حجم اشتراک '||username||' مصرف شده است.','quota:'||id||':'||quota_bytes FROM vpn_users WHERE NOT archived AND quota_bytes IS NOT NULL AND used_rx+used_tx>=quota_bytes*.9 ON CONFLICT(dedupe) DO NOTHING""")
    return cur,net,now
def daemon():
    cpu,net,last=cpu_sample(),network_sample(),time.monotonic()
    while True:
        t=time.monotonic()
        try:
            with connect() as c: rows=c.execute('SELECT id,user_id FROM sessions WHERE ended_at IS NULL ORDER BY id').fetchall()
            for s in rows:
                try: monitor_session(s['id'],s['user_id'])
                except Exception: log.exception('session monitor failed: %s',s['id'])
            if time.monotonic()-last>=10: cpu,net,last=metrics(cpu,net,last)
        except Exception: log.exception('monitor unavailable; firewall leases expire automatically')
        time.sleep(max(.2,5-(time.monotonic()-t)))
if __name__=='__main__':
    try:
        {'up':up,'down':down,'daemon':daemon}[sys.argv[1]]()
    except Exception: log.exception('gateway operation failed'); sys.exit(1)
