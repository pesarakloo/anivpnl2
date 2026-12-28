import sys,getpass
from .db import connect
from .security import password_hash,make_password
if __name__=='__main__':
    password=make_password()
    with connect() as c:
        r=c.execute("INSERT INTO operators(username,password_hash,role,display_name) VALUES ('admin',%s,'admin','مدیر سیستم') ON CONFLICT(username) DO NOTHING RETURNING id",(password_hash(password),)).fetchone()
        if not r: raise SystemExit('admin already exists')
        c.execute("INSERT INTO plans(name,days,quota_bytes,price,max_conn,down_mbps,up_mbps) VALUES ('اقتصادی',30,53687091200,100000,1,20,10),('حرفه‌ای',30,214748364800,250000,2,50,25),('نامحدود',30,NULL,400000,3,0,0)")
    print(password)
