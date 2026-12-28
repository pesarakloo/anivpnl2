"""Upgrade the exact dedicated Ani VPN nginx configuration, not other virtual hosts."""
from pathlib import Path
import subprocess, sys
p=Path('/etc/nginx/conf.d/anivpn.conf')
s=p.read_text()
if 'zone=ani_customer' in s:
    if 'location = /api/public/customer' not in s: sys.exit('Incomplete existing customer rate-limit configuration.')
    sys.exit(0)
zone='limit_req_zone $binary_remote_addr zone=ani_login:10m rate=5r/m;'
location=' location / {\n  proxy_pass http://127.0.0.1:8890;'
if s.count(zone)!=1 or s.count(location)!=1:
    sys.exit('Custom Nginx config detected; preserve it and configure a rate limit manually.')
s2=s.replace(zone,zone+'\nlimit_req_zone $binary_remote_addr zone=ani_customer:10m rate=30r/m;').replace(location,''' location = /api/public/customer {
  limit_req zone=ani_customer burst=15 nodelay;
  limit_req_status 429;
  access_log off;
  proxy_pass http://127.0.0.1:8890;
  proxy_set_header Host $host;
  proxy_set_header X-Forwarded-Proto https;
  proxy_set_header X-Forwarded-For $remote_addr;
 }
'''+location)
try:
    p.write_text(s2)
    subprocess.run(['nginx','-t'],check=True)
    subprocess.run(['systemctl','reload','nginx.service'],check=True)
except Exception:
    p.write_text(s)
    subprocess.run(['systemctl','reload','nginx.service'],check=False)
    raise
