/* DOM-light rendering smoke checks; run with Node. Network and browser APIs are mocked. */
const vm=require('vm'),fs=require('fs'),path=require('path'),assert=require('assert');
const base=path.join(__dirname,'..','web');
function context(hash=''){
 const elements={'#app':{innerHTML:''},'#modal-root':{innerHTML:'',querySelector:()=>null},'#modalform':{addEventListener(){}},'#toast':{innerHTML:''},'#view':{innerHTML:''},'#customer':{innerHTML:''}};
 const cls={contains:()=>false,add(){},toggle(){},remove(){}};
 const doc={documentElement:{},body:{classList:cls},querySelector:k=>elements[k]||null,addEventListener(){},hidden:false};
 const store=new Map();
 const sandbox={document:doc,window:{addEventListener(){}},location:{origin:'https://vpn.test:8443',hash},localStorage:{getItem:k=>store.get(k),setItem:(k,v)=>store.set(k,v)},setInterval(){},setTimeout(){},clearTimeout(){},fetch:async()=>({ok:false,status:401,json:async()=>({detail:'Sign in'})}),console,Date,Intl};
 vm.createContext(sandbox);return {sandbox,elements,run:code=>vm.runInContext(code,sandbox)};
}
const a=context();a.run(fs.readFileSync(path.join(base,'app.js'),'utf8'));
a.run('loginView()');assert(a.elements['#app'].innerHTML.includes('Welcome to Ani VPN'));assert(!a.elements['#app'].innerHTML.includes('login-kind'));assert.equal(a.sandbox.document.documentElement.dir,'ltr');
a.run('lang="fa";applyLanguage();loginView()');assert.equal(a.sandbox.document.documentElement.dir,'rtl');assert(a.elements['#app'].innerHTML.includes('نام کاربری'));
a.run('lang="en";applyLanguage();S.me={username:"admin",role:"admin",brand:"Ani VPN",node_name:"Gateway"};shell()');assert(!a.elements['#app'].innerHTML.includes('data-page="plans"'));assert(!a.elements['#app'].innerHTML.includes('data-page="resellers"'));assert(!a.elements['#app'].innerHTML.includes('data-page="tickets"'));
a.run('userModal()');let html=a.elements['#modal-root'].innerHTML;assert(html.includes('name="quota_gb"'));assert(!html.includes('name="plan_id"'));assert(!html.includes('name="quota_rx_gb"'));assert(!html.includes('name="quota_tx_gb"'));
a.run('S.items=[{id:1,username:"test01",display_name:"Test",status:"active",activated_at:"2026-01-01T00:00:00Z",expires_at:"2027-01-01T00:00:00Z",quota_bytes:10737418240,duration_days:30,max_conn:2}];userModal(1)');
html=a.elements['#modal-root'].innerHTML;assert(html.includes('name="quota_gb"')&&html.includes('value="10"')&&html.includes('name="expires_at"')&&html.includes('datetime-local'));
let patch=a.run('userPatchBody({quota_gb:"25",expires_at:"2027-04-03T08:30:00",max_conn:"2"},S.items[0])');
assert.equal(patch.quota_gb,25);assert.equal(patch.expires_at,new Date("2027-04-03T08:30:00").toISOString());
patch=a.run('userPatchBody({quota_gb:"",expires_at:localExpiry(S.items[0].expires_at),max_conn:"2"},S.items[0])');
assert.equal(patch.quota_gb,null);assert(!("expires_at" in patch));
a.run('dashboard({stats:{total:1,online:1,connections:1,active:1,inactive:0,expiring:0,expired:0},traffic:[],metrics:null,recent:[],settings:{}})');assert(a.elements['#view'].innerHTML.includes('https://t.me/anivpn'));
a.run('lang="fa";applyLanguage();dashboard({stats:{total:1,online:1,connections:1,active:1,inactive:0,expiring:0,expired:0},traffic:[],metrics:null,recent:[],settings:{}})');assert(a.elements['#view'].innerHTML.includes('عضویت در کانال'));assert(a.elements['#view'].innerHTML.includes('همیشه متصل، همیشه باخبر'));assert(!a.elements['#view'].innerHTML.includes('Stay connected. Stay informed.'));a.run('lang="en";applyLanguage()');
a.run('settingsView({settings:{brand:"Ani VPN",node_name:"Gateway",country:"Finland",tls_status:"ready",tls_cert_path:"/etc/anivpn/panel.crt",tls_key_path:"/etc/anivpn/panel.key"},host:"vpn.test",dns:"1.1.1.1",pool:"10.77.0.0/24",radius:"127.0.0.1:1812"},[])');assert(a.elements['#view'].innerHTML.includes('name="cert_path"'));assert(a.elements['#view'].innerHTML.includes('name="key_path"'));
const c=context('#'+'x'.repeat(43));c.run(fs.readFileSync(path.join(base,'customer.js'),'utf8'));
c.run('user={brand:"Ani VPN",username:"tester",display_name:"Test account",state:"active",online:1,max_conn:3,expires_at:null,quota_bytes:10737418240,used_bytes:1073741824,remaining_bytes:9663676416,password:"test-password",psk:"test-psk",host:"vpn.test"};render()');
html=c.elements['#customer'].innerHTML;assert(html.includes('Remaining data'));assert(html.includes('Connected devices'));assert(html.includes('data-key="password"'));assert(html.includes('data-key="psk"'));assert(!html.includes('test-password'));
c.run('visible=true;render()');assert(c.elements['#customer'].innerHTML.includes('test-password'));
c.run('lang="fa";render()');assert.equal(c.sandbox.document.documentElement.dir,'rtl');assert(c.elements['#customer'].innerHTML.includes('حجم باقی‌مانده'));
console.log('PASS: bilingual login/navigation, admin form, Telegram banner, TLS settings, customer fields and masked/revealed credentials');
