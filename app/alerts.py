"""Per-boutique event queue and private, per-user notification centre."""
import json
from datetime import datetime, timedelta
from . import store
from .booking import TZ

TOPICS = {
    'trial': ('Free trial ending', 'Your Ivory Bridal trial'),
    'lead': ('New enquiries & leads', 'New online enquiry'),
    'visit': ('New appointments', 'New appointment'),
    'cancel': ('Cancellations', 'Appointment cancelled'),
    'move': ('Time or stylist changes', 'Appointment changed'),
    'bride': ('New brides', 'New bride registered'),
    'shortlist': ('Dress shortlist changes', 'Shortlist updated'),
    'payment': ('Payments & deposits', 'Payment received'),
    'due': ('Outstanding payments', 'Payment outstanding'),
    'order': ('Dress orders & sales', 'Dress order updated'),
    'ready': ('Ready for collection', 'Dress ready to collect'),
    'wait': ('Cancellation list', 'Cancellation list updated'),
    'tomorrow': ('Tomorrow’s appointments · 5 pm', 'Tomorrow’s appointments'),
    'summary': ('Daily overview · 8 am', 'Your day at a glance'),
}
FINANCE = {'payment','due'}
DEFAULTS = ['trial','lead','visit','move','cancel','wait','ready','payment']
SCHEMA = """
CREATE TABLE IF NOT EXISTS pwa_gate(scope TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS pwa_preferences(
 person TEXT PRIMARY KEY, shop TEXT NOT NULL, options TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS pwa_team ON pwa_preferences(shop);
CREATE TABLE IF NOT EXISTS pwa_devices(
 endpoint TEXT PRIMARY KEY, person TEXT NOT NULL, session TEXT NOT NULL,
 encrypted TEXT NOT NULL, added INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS pwa_person ON pwa_devices(person);
CREATE TABLE IF NOT EXISTS pwa_events(
 id INTEGER PRIMARY KEY AUTOINCREMENT, shop TEXT, topic TEXT, kind TEXT, ref TEXT,
 staff TEXT DEFAULT '', created INTEGER DEFAULT(unixepoch()));
CREATE TABLE IF NOT EXISTS pwa_inbox(
 id TEXT PRIMARY KEY, person TEXT, topic TEXT, kind TEXT, ref TEXT, detail TEXT,
 created INTEGER, seen INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS pwa_history ON pwa_inbox(person,created);
CREATE TABLE IF NOT EXISTS pwa_delivery(
 notice TEXT REFERENCES pwa_inbox(id) ON DELETE CASCADE,
 endpoint TEXT REFERENCES pwa_devices(endpoint) ON DELETE CASCADE,
 attempts INTEGER DEFAULT 0, due INTEGER NOT NULL, PRIMARY KEY(notice,endpoint));
CREATE INDEX IF NOT EXISTS pwa_jobs ON pwa_delivery(due);
CREATE TABLE IF NOT EXISTS pwa_schedule(person TEXT, day TEXT, topic TEXT,
 PRIMARY KEY(person,day,topic));
CREATE TRIGGER IF NOT EXISTS pwa_signout AFTER DELETE ON sessions BEGIN
 DELETE FROM pwa_devices WHERE session=OLD.token;
END;
"""
# Trigger records are inserted in the business transaction. A rollback drops both.
RULES = [
 ('bride','INSERT ON users',"NEW.role='bride'",'bride','bride','id'),
 ('cancel','UPDATE ON appointments',"NEW.status='cancelled' AND OLD.status!='cancelled'",'cancel','visit','id'),
 ('move','UPDATE ON appointments',"""NEW.status IN ('confirmed','requested') AND
 (OLD.date!=NEW.date OR OLD.time!=NEW.time OR OLD.staff_id!=NEW.staff_id)""",'move','visit','id'),
 ('wait','INSERT ON waitlist','1','wait','wait','id'),
 ('wait_change','UPDATE ON waitlist','OLD.status!=NEW.status','wait','wait','id'),
 ('order','INSERT ON bridal_orders',"NEW.stage!='Ready to collect'",'order','order','bride_id'),
 ('sale','UPDATE ON bridal_orders',"""NEW.stage!='Ready to collect' AND
 (OLD.stage!=NEW.stage OR OLD.total!=NEW.total OR OLD.dress_id!=NEW.dress_id)""",'order','order','bride_id'),
 ('ready','UPDATE ON bridal_orders',"OLD.stage!=NEW.stage AND NEW.stage='Ready to collect'",'ready','order','bride_id'),
 ('ready_new','INSERT ON bridal_orders',"NEW.stage='Ready to collect'",'ready','order','bride_id'),
 ('deposit','INSERT ON bridal_orders','NEW.paid>0','payment','order','bride_id'),
 ('payment','UPDATE ON bridal_orders','NEW.paid>OLD.paid','payment','order','bride_id'),
 ('fee','UPDATE ON booking_fees','NEW.paid>OLD.paid','payment','fee','visit'),
]
def setup(c):
    c.executescript(SCHEMA)
    for name, action, condition, topic, kind, ref in RULES:
        staff = 'NEW.staff_id' if kind=='visit' else "''"
        c.execute(f"""CREATE TRIGGER IF NOT EXISTS pwa_{name} AFTER {action}
          WHEN ({condition}) AND EXISTS (SELECT 1 FROM pwa_preferences WHERE shop=NEW.shop_id)
          BEGIN INSERT INTO pwa_events(shop,topic,kind,ref,staff)
          VALUES(NEW.shop_id,'{topic}','{kind}',NEW.{ref},{staff}); END""")

def emit(c,shop,topic,kind,ref,staff=''):
    c.execute("""INSERT INTO pwa_events(shop,topic,kind,ref,staff)
        SELECT ?,?,?,?,? WHERE EXISTS(SELECT 1 FROM pwa_preferences WHERE shop=?)""",
        (shop,topic,kind,ref,staff,shop))

def enabled(c,sid):
    from . import trials
    return bool(c.execute("""SELECT 1 FROM shops WHERE id=? AND active=1
        AND EXISTS(SELECT 1 FROM pwa_gate WHERE scope IN ('all',?))""",(sid,sid)).fetchone()
        and not trials.blocked(c,sid))

def configure(c,mode):
    if mode not in ('pilot','all','off'):
        raise ValueError('Unknown rollout')
    scope=mode
    if mode=='all' and not c.execute("""SELECT 1 FROM pwa_gate WHERE scope='all'
          OR scope IN (SELECT id FROM shops WHERE slug='marks-boutique' AND active=1)""").fetchone():
        raise ValueError('Enable the Marks Boutique pilot before a general rollout.')
    if mode=='pilot':
        row=c.execute("SELECT id FROM shops WHERE slug='marks-boutique' AND active=1").fetchone()
        if not row:
            raise ValueError('Active marks-boutique not found. No change made.')
        scope=row[0]
    c.execute('DELETE FROM pwa_gate')
    if mode!='off':
        c.execute('INSERT INTO pwa_gate VALUES(?)',(scope,))
    if mode!='all':
        c.execute('DELETE FROM pwa_events WHERE shop!=?',(scope,))
        c.execute('DELETE FROM pwa_devices WHERE person IN (SELECT person FROM pwa_preferences WHERE shop!=?)',(scope,))

def topics(user):
    return {k:v for k,v in TOPICS.items() if k not in FINANCE | {'trial'} or user['role']=='owner'}

def options(c,user,create=False):
    row=c.execute('SELECT options FROM pwa_preferences WHERE person=? AND shop=?',(user['id'],user['shop_id'])).fetchone()
    if row:
        prefs=json.loads(row[0])
        if user['role']=='owner' and 'trial_choice' not in prefs and 'trial' not in prefs['topics']:
            prefs['topics'].append('trial')
        return prefs
    prefs=dict(topics=[k for k in DEFAULTS if k in topics(user)],mine=False,quiet=False,start='20:00',end='08:00')
    if create:
        save(c,user,prefs)
    return prefs

def save(c,user,prefs):
    c.execute("""INSERT INTO pwa_preferences VALUES(?,?,?)
        ON CONFLICT(person) DO UPDATE SET options=excluded.options""",
        (user['id'],user['shop_id'],json.dumps(prefs)))

def quiet(prefs,local):
    start,end=prefs['start'],prefs['end']
    clock=local.strftime('%H:%M')
    return prefs['quiet'] and (start<=clock<end if start<end else clock>=start or clock<end)

def unread(c,person):
    return c.execute("SELECT count(*) FROM pwa_inbox WHERE person=? AND seen=0",(person,)).fetchone()[0]

def notify(c,user,prefs,topic,kind,ref,detail,stamp):
    if topic not in prefs['topics'] or topic not in topics(user):
        return
    ident=store.uid()
    c.execute('INSERT INTO pwa_inbox VALUES(?,?,?,?,?,?,?,0)',(ident,user['id'],topic,kind,ref,detail if kind=='day' else '',stamp))
    if not quiet(prefs,datetime.fromtimestamp(stamp,TZ)):
        c.execute("""INSERT INTO pwa_delivery(notice,endpoint,due)
            SELECT ?,endpoint,? FROM pwa_devices WHERE person=?""",(ident,stamp,user['id']))

def team(c,sid=None):
    return c.execute("""SELECT u.*,p.options FROM pwa_preferences p JOIN users u
       ON u.id=p.person AND u.shop_id=p.shop WHERE active=1 AND role IN ('owner','staff')
       AND (? IS NULL OR p.shop=?)""",(sid,sid)).fetchall()

def describe(c,e):
    sid,ref=e['shop'],e['ref']
    if e['kind'] in ('visit','fee'):
        row=c.execute("""SELECT u.name,a.date,a.time,a.staff_id FROM appointments a
            JOIN users u ON u.id=a.bride_id WHERE a.shop_id=? AND a.id=?""",(sid,ref)).fetchone()
        if row:
            return f"{row['name']} · {row['date']} at {row['time']}",row['staff_id']
    else:
        if e['kind']=='wait':
            row=c.execute('SELECT user_id FROM waitlist WHERE shop_id=? AND id=?',(sid,ref)).fetchone()
            ref=row[0] if row else ''
        row=c.execute("SELECT name FROM users WHERE shop_id=? AND id=? AND active=1",(sid,ref)).fetchone()
        if row:
            return row[0],''
    return '', ''

def drain(c,stamp):
    # Combine overlapping alerts from one booking or a bulk shortlist edit.
    grouped={}
    for e in c.execute('SELECT * FROM pwa_events ORDER BY id LIMIT 300').fetchall():
        c.execute('DELETE FROM pwa_events WHERE id=?',(e['id'],))
        if stamp-e['created']>86400 or not enabled(c,e['shop']):
            continue
        detail,assigned=describe(c,e)
        if not detail:
            continue
        for u in team(c,e['shop']):
            p=json.loads(u['options'])
            if e['topic'] not in p['topics'] or (p['mine'] and assigned and assigned!=u['id']):
                continue
            key=(u['id'],e['kind'],e['ref'], 'booking' if e['topic'] in ('lead','visit') else e['topic'])
            grouped.setdefault(key,(u,p,e,detail))
    for u,p,e,detail in grouped.values():
        notify(c,u,p,e['topic'],e['kind'],e['ref'],detail,stamp)

def balances(c,sid,day):
    return c.execute("""SELECT 'order',o.bride_id,u.name FROM bridal_orders o JOIN users u ON u.id=o.bride_id
        WHERE o.shop_id=? AND o.stage!='Cancelled' AND o.total>o.paid AND
        ((coalesce(o.balance_due,'')!='' AND o.balance_due<=?) OR EXISTS
        (SELECT 1 FROM dress_dues d WHERE d.shop_id=o.shop_id AND d.bride=o.bride_id AND d.day<=? AND d.threshold>o.paid))
        UNION ALL SELECT 'fee',f.visit,u.name FROM booking_fees f JOIN appointments a ON a.id=f.visit
        JOIN users u ON u.id=a.bride_id WHERE f.shop_id=? AND f.paid<f.amount
        AND a.status IN ('confirmed','requested')""",(sid,day,day,sid)).fetchall()

def schedule(c,stamp):
    local=datetime.fromtimestamp(stamp,TZ)
    day=local.date().isoformat()
    tomorrow=(local.date()+timedelta(days=1)).isoformat()
    for u in team(c):
        sid=u['shop_id']
        if not enabled(c,sid):
            continue
        p=json.loads(u['options'])
        for topic,hour in [('summary',8),('tomorrow',17),('due',9)]:
            if local.hour!=hour or topic not in p['topics'] or topic not in topics(u):
                continue
            if not c.execute('INSERT OR IGNORE INTO pwa_schedule VALUES(?,?,?)',(u['id'],day,topic)).rowcount:
                continue
            if topic=='due':
                for kind,ref,name in balances(c,sid,day):
                    notify(c,u,p,topic,kind,ref,name,stamp)
                continue
            target=tomorrow if topic=='tomorrow' else day
            rows=c.execute("""SELECT time,status FROM appointments WHERE shop_id=? AND date=?
             AND status IN ('requested','confirmed') AND (?=0 OR staff_id=?) ORDER BY time""",
             (sid,target,p['mine'],u['id'])).fetchall()
            pending=sum(r['status']=='requested' for r in rows)
            detail=f"{len(rows)} visits · {pending} awaiting confirmation"
            if rows:
                detail+=' · First at '+rows[0]['time']
            notify(c,u,p,topic,'day',target,detail,stamp)
    c.execute('DELETE FROM pwa_schedule WHERE day<?',(day,))
    c.execute('DELETE FROM pwa_inbox WHERE created<?',(stamp-30*86400,))
    c.execute('DELETE FROM pwa_devices WHERE session NOT IN (SELECT token FROM sessions WHERE expires>?)',(stamp,))

if __name__=='__main__':
    import sys
    with store.transaction() as db:
        configure(db,sys.argv[1])
    print('Ivory Bridal PWA mode:',sys.argv[1])
