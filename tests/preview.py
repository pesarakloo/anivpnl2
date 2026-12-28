"""Browser smoke test using explicit synthetic data. Never deployed by install.sh."""
import json, time, threading, functools, os
from datetime import datetime, timezone, timedelta
from pathlib import Path
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[1]
NOW=datetime.now(timezone.utc)
GB=1024**3
plans=[dict(id=1,name='اقتصادی',days=30,quota_bytes=50*GB,price=100000,max_conn=1,down_mbps=20,up_mbps=10,enabled=True),dict(id=2,name='حرفه‌ای',days=30,quota_bytes=200*GB,price=250000,max_conn=2,down_mbps=50,up_mbps=25,enabled=True),dict(id=3,name='نامحدود',days=30,quota_bytes=None,price=400000,max_conn=3,down_mbps=0,up_mbps=0,enabled=True)]
names=['علی رضایی','مریم احمدی','محمد کریمی','سارا حسینی','امین محمدی','ندا رحیمی']
users=[dict(id=i+1,username=['ali_reza','maryam_a','mohammad_k','sara_h','amin_m','neda_r'][i],display_name=n,status='active',state=['active','active','expired','pending','active','active'][i],plan_id=plans[i%3]['id'],plan_name=plans[i%3]['name'],used_rx=(i+1)*GB,used_tx=(4+i*2)*GB,quota_bytes=plans[i%3]['quota_bytes'],max_conn=plans[i%3]['max_conn'],online=1 if i in (0,1,4) else 0,duration_days=30,expires_at=(NOW+timedelta(days=(10,18,-2,0,4,22)[i])).isoformat() if i!=3 else None,start_mode='first' if i==3 else 'immediate',down_mbps=20,up_mbps=10,note='',email='',bound_ip=None) for i,n in enumerate(names)]
me=dict(role='admin',id=1,username='admin',display_name='مدیر سیستم',csrf='preview',brand='Ani VPN',node_name='Gateway 01',totp_enabled=False)
sessions=[dict(id=i+1,username=u['username'],display_name=u['display_name'],peer_ip='203.0.113.'+str(i+1),vpn_ip='10.77.0.'+str(i+10),started_at=(NOW-timedelta(minutes=40+i*7)).isoformat(),ended_at=None,rx=(i+1)*GB//10,tx=(i+2)*GB//4,disconnect_requested=False) for i,u in enumerate(users[:3])]
def dashboard():
    traffic=[dict(bucket=(NOW-timedelta(days=6-i)).isoformat(),rx=v*GB,tx=w*GB) for i,(v,w) in enumerate([(9,22),(14,35),(11,28),(22,49),(15,39),(28,62),(24,54)])]
    return dict(stats=dict(total=248,active=203,online=46,connections=57,expiring=12,expired=26,inactive=19),traffic=traffic,metrics=dict(updated_at=datetime.now(timezone.utc).isoformat(),data=dict(cpu=28,ram=53,disk=36,rx_bps=42800000,tx_bps=18700000,services=dict(ipsec=True,l2tp=True,radius=True,database=True))),recent=users,settings=dict(brand='Ani VPN',node_name='Gateway 01',country='ایران'),server='vpn.example.test')
class Handler(SimpleHTTPRequestHandler):
    def __init__(self,*args,**kwargs):super().__init__(*args,directory=str(ROOT/'web'),**kwargs)
    def log_message(self,*a):pass
    def answer(self,data,status=200):
        b=json.dumps(data,ensure_ascii=False).encode(); self.send_response(status);self.send_header('Content-type','application/json');self.send_header('Content-length',str(len(b)));self.end_headers();self.wfile.write(b)
    def do_GET(self):
        path=self.path.split('?')[0]
        if path.startswith('/api/'):
            data={'/api/me':me,'/api/dashboard':dashboard(),'/api/plans':plans,'/api/users':users,'/api/sessions':sessions,'/api/notifications':[],'/api/ledger':[],'/api/resellers':[],'/api/tickets':[],'/api/audit':[],'/api/settings':dict(settings=dashboard()['settings'],host='vpn.example.test',dns='1.1.1.1',radius='127.0.0.1:1812',pool='10.77.0.0/24'),'/api/login-sessions':[]}
            self.answer(data.get(path,{}));return
        if path=='/':
            content=(ROOT/'web/index.html').read_text().replace('<head>','<head><script>window.ANI_DEMO=true</script>').encode()
            self.send_response(200);self.send_header('Content-Type','text/html');self.end_headers();self.wfile.write(content);return
        self.path=self.path.replace('/assets/','/');return super().do_GET()
    def do_POST(self):
        data=json.loads(self.rfile.read(int(self.headers['content-length']))) if self.headers.get('content-length') else {}
        if self.path=='/api/users':
            u=dict(users[0],id=len(users)+1,username=data['username'],display_name=data['display_name'] or data['username'],online=0,state='active');users.insert(0,u);self.answer(dict(id=u['id'],username=u['username'],password='Demo-not-a-real-password'));return
        self.answer({'ok':True})
    def do_PATCH(self):self.do_POST()
    def do_DELETE(self):self.answer({'ok':True})
def main():
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    errors=[]
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path='/usr/bin/chromium',args=['--no-sandbox'])
        page=browser.new_page(viewport={'width':1440,'height':1000},device_scale_factor=1)
        page.on('pageerror',lambda e:errors.append(str(e)))
        page.goto('http://127.0.0.1:'+str(server.server_port));page.wait_for_selector('#trafficChart')
        page.screenshot(path=str(ROOT.parent/'Ani-VPN-Preview.png'),full_page=True)
        page.locator('[data-action=new-user]').first.click();page.wait_for_selector('#modalform')
        page.fill('[name=username]','tested_user');page.fill('[name=display_name]','کاربر آزمایشی');page.select_option('[name=plan_id]','1');page.locator('#modalform button[type=submit]').click();page.wait_for_selector('.credential,.kv')
        assert page.get_by_text('حساب ایجاد شد').count()==1
        page.locator('[data-action=close-modal]').last.click()
        page.locator('.navlink[data-page=users]').click();page.wait_for_selector('#usersearch')
        page.fill('#usersearch','tested_user');assert page.locator('.table tbody tr').count()==1
        page.locator('.navlink[data-page=plans]').click();page.wait_for_selector('.plan')
        assert page.locator('.plan').count()==3
        page.locator('.navlink[data-page=sessions]').click();page.wait_for_selector('.table')
        assert page.locator('.table tbody tr').count()==3
        page.locator('[data-action=theme]').click();assert page.locator('body.dark').count()==1
        page.locator('[data-action=theme]').click();page.locator('.navlink[data-page=dashboard]').click();page.wait_for_selector('#trafficChart')
        page.set_viewport_size({'width':390,'height':844});page.wait_for_timeout(200)
        page.screenshot(path=str(ROOT.parent/'mobile-preview.png'),full_page=True)
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth+1')
        assert not errors,errors
        print('PASS: mocked dashboard, user creation, filtering, plans, session listing, theme, mobile overflow')
        browser.close()
    server.shutdown()
if __name__=='__main__':main()
