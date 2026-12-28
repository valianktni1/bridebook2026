import os,sqlite3,secrets,hashlib,hmac,json,time
from pathlib import Path
from contextlib import contextmanager
from cryptography.fernet import Fernet
DATA=Path(os.environ.get('DATA_DIR','./data')).resolve()
BASE=os.environ.get('PUBLIC_URL','https://bridebook.ivorydigital.uk').rstrip('/')
ADMIN='admin@ivorydigital.uk'
SCHEMA='''
CREATE TABLE IF NOT EXISTS shops(id TEXT PRIMARY KEY,name TEXT NOT NULL,slug TEXT UNIQUE NOT NULL,email TEXT NOT NULL,phone TEXT DEFAULT '',address TEXT DEFAULT '',active INTEGER DEFAULT 1,rooms INTEGER DEFAULT 2,buffer INTEGER DEFAULT 15,hours TEXT NOT NULL,created INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS advanced_requests(
 id TEXT PRIMARY KEY, shop_id TEXT NOT NULL REFERENCES shops(id), name TEXT NOT NULL,
 email TEXT NOT NULL, contact TEXT NOT NULL, plan TEXT NOT NULL, created INTEGER NOT NULL,
 stage TEXT NOT NULL DEFAULT 'New', base INTEGER, extra INTEGER, renewal TEXT, revision INTEGER NOT NULL DEFAULT 0);
CREATE UNIQUE INDEX IF NOT EXISTS advanced_open ON advanced_requests(shop_id) WHERE stage!='Declined';
CREATE TABLE IF NOT EXISTS inventory_items(
 id TEXT PRIMARY KEY,shop_id TEXT NOT NULL REFERENCES shops(id),dress_id TEXT REFERENCES dresses(id),
 code TEXT COLLATE NOCASE NOT NULL,name TEXT NOT NULL,designer TEXT NOT NULL,size TEXT NOT NULL,
 colour TEXT NOT NULL,location TEXT NOT NULL,kind TEXT NOT NULL,cost INTEGER NOT NULL,retail INTEGER NOT NULL,
 threshold INTEGER NOT NULL,qty INTEGER NOT NULL CHECK(qty>=0),archived INTEGER NOT NULL DEFAULT 0,
 revision INTEGER NOT NULL DEFAULT 0,UNIQUE(shop_id,code));
CREATE TABLE IF NOT EXISTS trade_suppliers(
 id TEXT PRIMARY KEY,shop_id TEXT NOT NULL REFERENCES shops(id),name TEXT COLLATE NOCASE NOT NULL,
 contact TEXT NOT NULL,email TEXT NOT NULL,phone TEXT NOT NULL,notes TEXT NOT NULL,
 revision INTEGER DEFAULT 1 NOT NULL,UNIQUE(shop_id,name));
CREATE TABLE IF NOT EXISTS order_details(
 bride_id TEXT PRIMARY KEY REFERENCES users(id),shop_id TEXT NOT NULL REFERENCES shops(id),
 visit_id TEXT NOT NULL,source TEXT NOT NULL,item_id TEXT NOT NULL,supplier_id TEXT NOT NULL,
 style TEXT NOT NULL,designer TEXT NOT NULL,measurements TEXT NOT NULL,alterations TEXT NOT NULL,
 event_day TEXT NOT NULL,cost INTEGER NOT NULL,deposit INTEGER NOT NULL,po TEXT NOT NULL,
 supplier_ref TEXT NOT NULL,ordered TEXT NOT NULL);
CREATE UNIQUE INDEX IF NOT EXISTS supplier_po ON order_details(shop_id,po COLLATE NOCASE) WHERE po!='';
CREATE TABLE IF NOT EXISTS order_stock_lines(
 bride_id TEXT NOT NULL REFERENCES order_details(bride_id) ON DELETE CASCADE,
 shop_id TEXT NOT NULL REFERENCES shops(id),item_id TEXT NOT NULL REFERENCES inventory_items(id),
 units INTEGER NOT NULL CHECK(units BETWEEN 1 AND 999),retail INTEGER NOT NULL,cost INTEGER NOT NULL,
 PRIMARY KEY(bride_id,item_id));
CREATE TABLE IF NOT EXISTS booking_fees(
 visit TEXT PRIMARY KEY REFERENCES appointments(id), shop_id TEXT NOT NULL REFERENCES shops(id),
 amount INTEGER NOT NULL,paid INTEGER NOT NULL DEFAULT 0,credit INTEGER NOT NULL,credited INTEGER NOT NULL DEFAULT 0,
 terms TEXT NOT NULL,auto INTEGER NOT NULL,token TEXT UNIQUE NOT NULL,method TEXT NOT NULL,
 session TEXT NOT NULL DEFAULT '',account TEXT NOT NULL DEFAULT '',checkout TEXT NOT NULL DEFAULT '',
 revision INTEGER NOT NULL DEFAULT 0,CHECK(paid>=0 AND paid<=amount));
CREATE UNIQUE INDEX IF NOT EXISTS fee_sessions ON booking_fees(session) WHERE session!='';
CREATE TABLE IF NOT EXISTS shop_payments(
 id TEXT PRIMARY KEY,shop_id TEXT NOT NULL REFERENCES shops(id),bride TEXT NOT NULL REFERENCES users(id),
 target TEXT NOT NULL,amount INTEGER NOT NULL,method TEXT NOT NULL,actor TEXT NOT NULL,created INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS payment_history ON shop_payments(shop_id,bride,target);
CREATE TABLE IF NOT EXISTS dress_dues(
 shop_id TEXT NOT NULL REFERENCES shops(id),bride TEXT NOT NULL REFERENCES users(id),day TEXT NOT NULL,
 threshold INTEGER NOT NULL,part INTEGER NOT NULL,PRIMARY KEY(shop_id,bride,day));
CREATE TABLE IF NOT EXISTS inventory_moves(
 id INTEGER PRIMARY KEY,item_id TEXT NOT NULL REFERENCES inventory_items(id),actor TEXT NOT NULL,
 created INTEGER NOT NULL,action TEXT NOT NULL,previous INTEGER NOT NULL,balance INTEGER NOT NULL,note TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS inventory_history ON inventory_moves(item_id,id);
CREATE TABLE IF NOT EXISTS users(id TEXT PRIMARY KEY,email TEXT NOT NULL,name TEXT NOT NULL,role TEXT NOT NULL CHECK(role IN ('admin','owner','staff','bride')),shop_id TEXT REFERENCES shops(id),password TEXT,active INTEGER DEFAULT 1,phone TEXT DEFAULT '',wedding TEXT DEFAULT '',notes TEXT DEFAULT '',created INTEGER NOT NULL);
CREATE UNIQUE INDEX IF NOT EXISTS user_email_shop ON users(email,coalesce(shop_id,''));
CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY,user_id TEXT NOT NULL REFERENCES users(id),csrf TEXT NOT NULL,expires INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS tokens(token TEXT PRIMARY KEY,user_id TEXT NOT NULL REFERENCES users(id),expires INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS types(id TEXT PRIMARY KEY,shop_id TEXT NOT NULL REFERENCES shops(id),name TEXT NOT NULL,duration INTEGER NOT NULL,guests INTEGER DEFAULT 3,active INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS closures(id TEXT PRIMARY KEY,shop_id TEXT NOT NULL REFERENCES shops(id),date TEXT NOT NULL,reason TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS appointments(id TEXT PRIMARY KEY,shop_id TEXT NOT NULL REFERENCES shops(id),bride_id TEXT NOT NULL REFERENCES users(id),staff_id TEXT NOT NULL REFERENCES users(id),type_id TEXT NOT NULL REFERENCES types(id),date TEXT NOT NULL,time TEXT NOT NULL,duration INTEGER NOT NULL,room INTEGER NOT NULL,guests INTEGER DEFAULT 0,status TEXT NOT NULL DEFAULT 'requested',notes TEXT DEFAULT '',staff_notes TEXT DEFAULT '',reminded INTEGER DEFAULT 0,created INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS visit_updates(
 appointment_id TEXT PRIMARY KEY REFERENCES appointments(id) ON DELETE CASCADE,
 details TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS attendance_history(
 appointment_id TEXT PRIMARY KEY REFERENCES appointments(id) ON DELETE CASCADE,
 previous TEXT NOT NULL CHECK(previous IN ('requested','confirmed')));
CREATE TABLE IF NOT EXISTS dresses(id TEXT PRIMARY KEY,shop_id TEXT NOT NULL REFERENCES shops(id),name TEXT NOT NULL,designer TEXT DEFAULT '',price INTEGER DEFAULT 0,size TEXT DEFAULT '',description TEXT DEFAULT '',image TEXT DEFAULT '',active INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS fitting_records(
 shop_id TEXT NOT NULL REFERENCES shops(id),bride_id TEXT NOT NULL REFERENCES users(id),
 created INTEGER NOT NULL, summary TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS fitting_history ON fitting_records(shop_id,bride_id,created);
CREATE TABLE IF NOT EXISTS favourites(user_id TEXT REFERENCES users(id),dress_id TEXT REFERENCES dresses(id),PRIMARY KEY(user_id,dress_id));
CREATE TABLE IF NOT EXISTS waitlist(id TEXT PRIMARY KEY,shop_id TEXT REFERENCES shops(id),user_id TEXT REFERENCES users(id),preferred TEXT DEFAULT '',notes TEXT DEFAULT '',status TEXT DEFAULT 'waiting',created INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS invoices(id TEXT PRIMARY KEY,number TEXT UNIQUE NOT NULL,shop_id TEXT REFERENCES shops(id),recipient TEXT NOT NULL,name TEXT NOT NULL,description TEXT NOT NULL,amount INTEGER NOT NULL,due TEXT NOT NULL,status TEXT DEFAULT 'draft',created INTEGER NOT NULL,paid INTEGER,issued INTEGER);
CREATE TABLE IF NOT EXISTS stripe_connections(shop_id TEXT NOT NULL REFERENCES shops(id),mode TEXT NOT NULL,account TEXT NOT NULL,ready INTEGER NOT NULL DEFAULT 0,PRIMARY KEY(shop_id,mode),UNIQUE(mode,account));
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS outbox(id TEXT PRIMARY KEY,shop_id TEXT REFERENCES shops(id),user_id TEXT REFERENCES users(id),recipient TEXT NOT NULL,subject TEXT NOT NULL,body TEXT NOT NULL,invoice_id TEXT REFERENCES invoices(id),appointment_id TEXT REFERENCES appointments(id),status TEXT DEFAULT 'queued',attempts INTEGER DEFAULT 0,next_attempt INTEGER NOT NULL,error TEXT DEFAULT '',created INTEGER NOT NULL,sent INTEGER);
CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY AUTOINCREMENT,actor TEXT,shop_id TEXT,action TEXT NOT NULL,created INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS limits(key TEXT PRIMARY KEY,count INTEGER NOT NULL,reset INTEGER NOT NULL);

'''
def now():return int(time.time())
def uid():return secrets.token_hex(16)
def digest(s):return hashlib.sha256(s.encode()).hexdigest()
class ClosingConnection(sqlite3.Connection):
 def __exit__(self,*args):
  try:return super().__exit__(*args)
  finally:self.close()
def connect():
 c=sqlite3.connect(DATA/'bridebook.sqlite3',timeout=15,factory=ClosingConnection);c.row_factory=sqlite3.Row;c.execute('PRAGMA foreign_keys=ON');c.execute('PRAGMA busy_timeout=15000');return c
@contextmanager
def transaction():
 c=connect()
 try:
  c.execute('BEGIN IMMEDIATE');yield c;c.commit()
 except: c.rollback();raise
 finally:c.close()
def init():
 DATA.mkdir(mode=0o700,parents=True,exist_ok=True)
 for name in ['uploads','backups']: (DATA/name).mkdir(mode=0o700,exist_ok=True)
 for filename,value in [('secret.key',Fernet.generate_key()),('bootstrap-token.txt',secrets.token_urlsafe(32).encode())]:
  p=DATA/filename
  try:
   fd=os.open(p,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
   with os.fdopen(fd,'wb') as f:f.write(value)
  except FileExistsError:pass
 with connect() as c:c.executescript(SCHEMA);c.execute('PRAGMA journal_mode=WAL')
 from .migrations import migrate
 migrate(connect,DATA)
 from . import alerts,trial_reminders,admin_bin
 with connect() as c:alerts.setup(c);c.executescript(trial_reminders.SCHEMA);c.executescript(admin_bin.SCHEMA)
 os.chmod(DATA/'bridebook.sqlite3',0o600)
 with connect() as c:ready=c.execute("SELECT 1 FROM users WHERE role='admin'").fetchone()
 if ready:(DATA/'bootstrap-token.txt').unlink(missing_ok=True)
def audit(c,u,action,shop=None):c.execute('INSERT INTO audit(actor,shop_id,action,created) VALUES(?,?,?,?)',(u['id'] if u else None,shop or (u['shop_id'] if u else None),action,now()))
def settings(c,key,default=None):
 r=c.execute('SELECT value FROM settings WHERE key=?',(key,)).fetchone();return json.loads(r[0]) if r else default
def put(c,key,value):c.execute('INSERT INTO settings VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',(key,json.dumps(value)))
def cipher():return Fernet((DATA/'secret.key').read_bytes())
def password_hash(p):
 if len(p)<12 or len(p)>200:raise ValueError('Use a password of 12–200 characters. A memorable phrase works well.')
 salt=secrets.token_bytes(16);value=hashlib.scrypt(p.encode(),salt=salt,n=16384,r=8,p=1);return salt.hex()+':'+value.hex()
def password_ok(p,encoded):
 if not encoded or len(p)>200:return False
 try:
  salt,value=encoded.split(':');return hmac.compare_digest(hashlib.scrypt(p.encode(),salt=bytes.fromhex(salt),n=16384,r=8,p=1).hex(),value)
 except ValueError:return False
def queue(c,to,subject,body,shop=None,user=None,invoice=None,appointment=None,category=None):
 if not category:category='billing' if invoice or subject.startswith('Payment recorded') else 'booking' if appointment else 'account' if '/activate?token=' in body else 'general'
 c.execute('INSERT INTO outbox(id,shop_id,user_id,recipient,subject,body,invoice_id,appointment_id,next_attempt,created,category) VALUES(?,?,?,?,?,?,?,?,?,?,?)',(uid(),shop,user,to,subject,body,invoice,appointment,now(),now(),category))
def revoke_links(c,user_id):
 c.execute('DELETE FROM tokens WHERE user_id=?',(user_id,))
 c.execute("""UPDATE outbox SET status='cancelled' WHERE user_id=? AND category='account'
           AND status IN ('queued','failed') AND instr(body,'/activate?token=')>0""",(user_id,))

def invite(c,u):
 raw=secrets.token_urlsafe(32)
 revoke_links(c,u['id'])
 c.execute('INSERT INTO tokens VALUES(?,?,?)',(digest(raw),u['id'],now()+7*86400))
 return BASE+'/activate?token='+raw
def limited(c,key,max_count=10,period=900):
 t=now();r=c.execute('SELECT * FROM limits WHERE key=?',(key,)).fetchone()
 if not r or r['reset']<t:c.execute('INSERT OR REPLACE INTO limits VALUES(?,?,?)',(key,1,t+period));return False
 if r['count']>=max_count:return True
 c.execute('UPDATE limits SET count=count+1 WHERE key=?',(key,));return False
