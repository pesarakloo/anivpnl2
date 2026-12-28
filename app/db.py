import os
import psycopg
from psycopg.rows import dict_row
def connect():
    return psycopg.connect(os.environ['DATABASE_URL'],row_factory=dict_row,connect_timeout=4,options='-c timezone=UTC -c statement_timeout=10000')
def audit(c,actor,action,target=''):
    c.execute('INSERT INTO audit(actor,action,target) VALUES (%s,%s,%s)',(actor,action,target))
