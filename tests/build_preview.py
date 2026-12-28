"""Generate a self-contained OFFLINE preview; not part of deployed server."""
import json,sys
from pathlib import Path
from datetime import datetime,timezone,timedelta
ROOT=Path(__file__).resolve().parents[1]
# Use smoke test fixtures without requiring a browser or database.
sys.modules['playwright']=__import__('types').ModuleType('playwright')
pw=__import__('types').ModuleType('playwright.sync_api');pw.sync_playwright=None;sys.modules['playwright.sync_api']=pw
from preview import me,plans,users,sessions,dashboard
data=dict(me=me,plans=plans,users=users,sessions=sessions,dashboard=dashboard(),resellers=[
  {'id':1,'username':'agency_tehran','display_name':'نمایندگی تهران','active':True,'credit':8500000,'user_limit':100,'users':34,'discount_pct':15}
],ledger=[{'username':'agency_tehran','amount':8500000,'description':'افزایش اعتبار اولیه','created_at':datetime.now(timezone.utc).isoformat()}],tickets=[],notifications=[
 {'id':1,'kind':'expiry','message':'اشتراک sara_h تا ۳ روز دیگر منقضی می‌شود.','created_at':datetime.now(timezone.utc).isoformat()}
],audit=[{'id':1,'actor':'admin:admin','action':'user.create','target':'ali_reza','created_at':datetime.now(timezone.utc).isoformat()}])
mock=r'''
window.ANI_DEMO=true;
const demoData=__DATA__;
let demoLogged=true,serial=1000;
const jsResponse=(v,status=200)=>new Response(JSON.stringify(v),{status,headers:{'Content-Type':'application/json'}});
window.fetch=async (url,options={})=>{
 let u=new URL(url,location.href),p=u.pathname.replace(/^\/api\//,'').split('/'),method=options.method||'GET',body=options.body?JSON.parse(options.body):{};
 if(p[0]==='login'){demoLogged=true;return jsResponse({csrf:'preview',role:'admin'})}
 if(p[0]==='logout'){demoLogged=false;return jsResponse({ok:true})}
 if(!demoLogged)return jsResponse({detail:'نمایش آزمایشی؛ دوباره وارد شوید'},401);
 if(p[0]==='me')return jsResponse(demoData.me);
 if(p[0]==='dashboard'){demoData.dashboard.metrics.updated_at=new Date().toISOString();demoData.dashboard.recent=demoData.users.slice(0,6);return jsResponse(demoData.dashboard)}
 if(p[0]==='settings'){if(method==='PUT'){Object.assign(demoData.dashboard.settings,body);demoData.me.brand=body.brand;demoData.me.node_name=body.node_name;return jsResponse({ok:true})}
 return jsResponse({settings:demoData.dashboard.settings,host:'vpn.example.test',dns:'1.1.1.1,9.9.9.9',radius:'127.0.0.1:1812',pool:'10.77.0.0/24'})}
 if(p[0]==='login-sessions')return jsResponse([]);
 if(p[0]==='2fa'&&p[1]==='setup')return jsResponse({secret:'DEMO-KEY-NOT-VALID'});
 if(p[0]==='2fa'){demoData.me.totp_enabled=p[1]==='enable';return jsResponse({ok:true})}
 if(p[0]==='password')return jsResponse({ok:true});
 const rows=demoData[p[0]];if(!Array.isArray(rows))return jsResponse({detail:'در پیش‌نمایش قابل انجام نیست'},404);
 if(method==='GET')return jsResponse(rows);
 let item=rows.find(x=>x.id===Number(p[1]));
 if(p[0]==='users'&&method==='POST'&&!p[1]){
  const pl=demoData.plans.find(x=>x.id===body.plan_id);if(rows.some(x=>x.username===body.username))return jsResponse({detail:'نام کاربری تکراری'},409);
  const x={...body,id:++serial,username:body.username,display_name:body.display_name||body.username,used_rx:0,used_tx:0,quota_bytes:pl?pl.quota_bytes:body.quota_gb?body.quota_gb*1073741824:null,plan_name:pl?.name||'سفارشی',max_conn:pl?.max_conn||body.max_conn||1,online:0,state:body.start_mode==='first'?'pending':'active',status:'active',expires_at:body.start_mode==='first'?null:new Date(Date.now()+(pl?.days||body.duration_days||30)*86400000).toISOString()};
  rows.unshift(x);demoData.dashboard.stats.total++;
  return jsResponse({id:x.id,username:x.username,password:'DEMO-'+Math.random().toString(36).slice(2)+'-ONLY'})
 }
 if(p[0]==='users'&&p[2]==='renew'&&item){item.expires_at=new Date(Math.max(Date.now(),new Date(item.expires_at).getTime()||0)+(body.days||30)*86400000).toISOString();item.state='active';if(item.quota_bytes)item.quota_bytes+=(body.extra_gb||0)*1073741824;return jsResponse({ok:true})}
 if(p[0]==='users'&&method==='DELETE'&&item){rows.splice(rows.indexOf(item),1);return jsResponse({ok:true})}
 if(p[0]==='sessions'&&item){item.disconnect_requested=true;return jsResponse({ok:true})}
 if(p[0]==='resellers'&&method==='POST'){let x={...body,id:++serial,users:0,active:true};rows.unshift(x);return jsResponse({id:x.id,username:x.username,password:'DEMO-RESELLER-ONLY'})}
 if(p[0]==='plans'){if('quota_gb'in body){body.quota_bytes=body.quota_gb?body.quota_gb*1073741824:null}if(!item){item={id:++serial};rows.unshift(item)}Object.assign(item,body);return jsResponse({id:item.id})}
 if(item){Object.assign(item,body);if(body.status)item.state=body.status;if(body.credit_delta)item.credit+=body.credit_delta;return jsResponse({ok:true})}
 return jsResponse({ok:true});
};
'''.replace('__DATA__',json.dumps(data,ensure_ascii=False))
html=(ROOT/'web/index.html').read_text()
html=html.replace('<link rel="stylesheet" href="/assets/style.css">','<style>\n'+(ROOT/'web/style.css').read_text()+'\n</style>')
html=html.replace('<script defer src="/assets/app.js"></script>','<script>\n'+mock+'\n</script>')
html=html.replace('</body>','<script>\n'+(ROOT/'web/app.js').read_text().replace('</script>','<\\/script>')+'\n</script>\n</body>')
(ROOT.parent/'Ani-VPN-Preview.html').write_text(html)
print('Offline preview generated:',len(html.encode()),'bytes')
