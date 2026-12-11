"""Additive schema upgrades. A pre-upgrade snapshot is kept before changing a used database."""
import os,sqlite3,time
from pathlib import Path

def migrate_v2(connect,data):
 with connect() as c:
  version=c.execute('PRAGMA user_version').fetchone()[0]
  if version>=2:return
  used=c.execute('SELECT count(*) FROM users').fetchone()[0]>0
 if used:
  target=data/'backups'/f'schema-v{version or 1}-before-v2-{time.time_ns()}.sqlite3'
  source=connect();dest=sqlite3.connect(target)
  try:source.backup(dest)
  finally:source.close();dest.close()
  os.chmod(target,0o600)
 additions={
 'users':{'job_title':"TEXT NOT NULL DEFAULT 'Bridal stylist'"},
 'shops':{'reminder_hours':'INTEGER NOT NULL DEFAULT 24','auto_confirm':'INTEGER NOT NULL DEFAULT 0','exclusive_days':"TEXT NOT NULL DEFAULT '[]'",'tagline':"TEXT NOT NULL DEFAULT 'A beautiful beginning.'"},
 'types':{'colour':"TEXT NOT NULL DEFAULT 'rose'",'exclusive':'INTEGER NOT NULL DEFAULT 0','days':"TEXT NOT NULL DEFAULT '[0,1,2,3,4,5,6]'",'public':'INTEGER NOT NULL DEFAULT 1','description':"TEXT NOT NULL DEFAULT ''",'sunday_extra':'INTEGER NOT NULL DEFAULT 0'},
 'appointments':{'exclusive':'INTEGER NOT NULL DEFAULT 0','prep':"TEXT NOT NULL DEFAULT '{}'",'updated':'INTEGER NOT NULL DEFAULT 0','revision':'INTEGER NOT NULL DEFAULT 0'},
 'waitlist':{'type_id':'TEXT REFERENCES types(id)','from_date':"TEXT NOT NULL DEFAULT ''",'to_date':"TEXT NOT NULL DEFAULT ''",'guests':'INTEGER NOT NULL DEFAULT 0'},
 'outbox':{'category':"TEXT NOT NULL DEFAULT 'general'"}}
 c=connect()
 try:
  c.execute('BEGIN IMMEDIATE')
  for table,columns in additions.items():
   existing={r[1] for r in c.execute('PRAGMA table_info('+table+')')}
   for name,declaration in columns.items():
    if name not in existing:c.execute(f'ALTER TABLE {table} ADD COLUMN {name} {declaration}')
  c.execute('CREATE TABLE IF NOT EXISTS bride_profiles(user_id TEXT PRIMARY KEY REFERENCES users(id),shop_id TEXT NOT NULL REFERENCES shops(id),data TEXT NOT NULL DEFAULT \'{}\')')
  c.execute('CREATE TABLE IF NOT EXISTS visit_favourites(appointment_id TEXT REFERENCES appointments(id),dress_id TEXT REFERENCES dresses(id),PRIMARY KEY(appointment_id,dress_id))')
  c.execute('CREATE INDEX IF NOT EXISTS appointment_shop_day ON appointments(shop_id,date,time)')
  c.execute('CREATE INDEX IF NOT EXISTS user_shop_role ON users(shop_id,role,name)')
  c.execute("UPDATE types SET colour=CASE WHEN lower(name) LIKE '%fitting%' THEN 'sage' WHEN lower(name) LIKE '%second%' OR lower(name) LIKE '%accessor%' THEN 'gold' WHEN lower(name) LIKE '%exclusive%' THEN 'lilac' ELSE 'rose' END")
  c.execute("UPDATE outbox SET category=CASE WHEN invoice_id IS NOT NULL OR subject LIKE 'Payment recorded%' THEN 'billing' WHEN appointment_id IS NOT NULL THEN 'booking' WHEN body LIKE '%/activate?token=%' THEN 'account' ELSE 'general' END")
  c.execute('PRAGMA user_version=2');c.commit()
 except:c.rollback();raise
 finally:c.close()


def migrate_v3(connect,data):
 migrate_v2(connect,data)
 with connect() as c:
  version=c.execute('PRAGMA user_version').fetchone()[0]
  if version>=3:return
  used=c.execute('SELECT count(*) FROM users').fetchone()[0]>0
 if used:
  target=data/'backups'/f'schema-v{version}-before-v3-{time.time_ns()}.sqlite3'
  fd=os.open(target,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600);os.close(fd)
  source=connect();dest=sqlite3.connect(target)
  try:source.backup(dest)
  finally:source.close();dest.close()
 with connect() as c:
  c.execute('BEGIN IMMEDIATE')
  c.execute("CREATE TABLE IF NOT EXISTS staff_schedules(user_id TEXT PRIMARY KEY REFERENCES users(id),shop_id TEXT NOT NULL REFERENCES shops(id),hours TEXT NOT NULL)")
  c.execute("CREATE TABLE IF NOT EXISTS staff_time_off(id TEXT PRIMARY KEY,shop_id TEXT NOT NULL REFERENCES shops(id),user_id TEXT NOT NULL REFERENCES users(id),from_date TEXT NOT NULL,to_date TEXT NOT NULL,from_time TEXT NOT NULL,to_time TEXT NOT NULL,all_day INTEGER NOT NULL DEFAULT 1,reason TEXT NOT NULL DEFAULT '')")
  c.execute('CREATE INDEX IF NOT EXISTS staff_off_dates ON staff_time_off(shop_id,user_id,from_date,to_date)')
  c.execute('PRAGMA user_version=3')


def migrate_v4(connect,data):
 migrate_v3(connect,data)
 with connect() as c:
  version=c.execute('PRAGMA user_version').fetchone()[0]
  if version>=4:return
  used=c.execute('SELECT count(*) FROM users').fetchone()[0]>0
 if used:
  target=data/'backups'/f'schema-v{version}-before-v4-{time.time_ns()}.sqlite3'
  fd=os.open(target,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600);os.close(fd)
  source=connect();dest=sqlite3.connect(target)
  try:source.backup(dest)
  finally:source.close();dest.close()
 with connect() as c:
  c.execute('BEGIN IMMEDIATE')
  additions={'appointments':{'attendance_confirmed':'INTEGER NOT NULL DEFAULT 0'},'dresses':{'colour':"TEXT NOT NULL DEFAULT ''",'location':"TEXT NOT NULL DEFAULT ''",'stock_kind':"TEXT NOT NULL DEFAULT 'Made to order'",'unavailable_from':"TEXT NOT NULL DEFAULT ''",'unavailable_until':"TEXT NOT NULL DEFAULT ''"}}
  for table,columns in additions.items():
   existing={r[1] for r in c.execute('PRAGMA table_info('+table+')')}
   for name,declaration in columns.items():
    if name not in existing:c.execute(f'ALTER TABLE {table} ADD COLUMN {name} {declaration}')
  c.execute("CREATE TABLE IF NOT EXISTS bridal_orders(bride_id TEXT PRIMARY KEY REFERENCES users(id),shop_id TEXT NOT NULL REFERENCES shops(id),dress_id TEXT NOT NULL DEFAULT '',stage TEXT NOT NULL,reference TEXT NOT NULL DEFAULT '',size TEXT NOT NULL DEFAULT '',colour TEXT NOT NULL DEFAULT '',expected TEXT NOT NULL DEFAULT '',fitting TEXT NOT NULL DEFAULT '',collection TEXT NOT NULL DEFAULT '',total INTEGER NOT NULL DEFAULT 0,paid INTEGER NOT NULL DEFAULT 0,balance_due TEXT NOT NULL DEFAULT '',notes TEXT NOT NULL DEFAULT '',updated INTEGER NOT NULL,revision INTEGER NOT NULL DEFAULT 1)")
  c.execute("CREATE TABLE IF NOT EXISTS waitlist_offers(id TEXT PRIMARY KEY,shop_id TEXT NOT NULL REFERENCES shops(id),wait_id TEXT NOT NULL REFERENCES waitlist(id),source_visit TEXT NOT NULL REFERENCES appointments(id),created INTEGER NOT NULL,expires INTEGER NOT NULL,status TEXT NOT NULL)")
  c.execute('CREATE INDEX IF NOT EXISTS orders_shop ON bridal_orders(shop_id)')
  c.execute('PRAGMA user_version=4')


def migrate(connect,data):
 migrate_v4(connect,data)
 with connect() as c:
  version=c.execute('PRAGMA user_version').fetchone()[0]
  if version>=5:return
  used=c.execute('SELECT count(*) FROM users').fetchone()[0]>0
 if used:
  target=data/'backups'/f'schema-v{version}-before-v5-{time.time_ns()}.sqlite3'
  fd=os.open(target,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600);os.close(fd)
  source=connect();dest=sqlite3.connect(target)
  try:source.backup(dest)
  finally:source.close();dest.close()
 with connect() as c:
  c.execute('BEGIN IMMEDIATE')
  c.execute("CREATE TABLE IF NOT EXISTS boutique_trials(shop_id TEXT PRIMARY KEY REFERENCES shops(id),email TEXT UNIQUE NOT NULL,started INTEGER NOT NULL,expires INTEGER NOT NULL,state TEXT NOT NULL DEFAULT 'trial' CHECK(state IN ('trial','active','paused')),reminded INTEGER NOT NULL DEFAULT 0,requested INTEGER NOT NULL DEFAULT 0,monthly INTEGER NOT NULL DEFAULT 2000,updated INTEGER NOT NULL)")
  c.execute('CREATE INDEX IF NOT EXISTS trial_expiry ON boutique_trials(state,expires)')
  c.execute('PRAGMA user_version=5')
