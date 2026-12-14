"""Render a fictional boutique with the production templates and an isolated database.
Run from a build checkout with the app dependencies. Never use a running server process.
"""
import asyncio, base64, gzip, json, os, re, sys, tempfile
from pathlib import Path
from types import SimpleNamespace
from datetime import timedelta

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
if 'app.store' in sys.modules:
    raise RuntimeError('Run the renderer in its own process')
private = tempfile.TemporaryDirectory()
os.environ.update(DATA_DIR=private.name, PUBLIC_URL='https://example.invalid', MAIL_WORKER='false', BACKUP_WORKER='false')
from app import main, store, studio, booking, journey, profiles, onboarding, readiness
assert store.DATA == Path(private.name).resolve()
store.init()
STATIC = ROOT / 'app/static'
def read(p):
    return p.read_text(encoding='utf-8').strip()
def day(n):
    return (start+timedelta(days=n)).isoformat()
start = booking.today()-timedelta(days=booking.today().weekday())
shop = '/shop/willow'
names = ['Olivia Bennett','Maya Rose','Grace Turner','Eva Carter','Lucy Blake','Zara Hill','Sophie Lane','Amelia Hart','Nina Patel','Holly Dale','Leah Thomas','Erin Brooks']
staff = [('a','Anna Ellis'), ('b','Harriet Wood'), ('c','Zoe Evans')]
types = [('t','Bridal appointment',120,3,'rose'), ('v','Second appointment',90,3,'gold'), ('f','Dress fitting',60,2,'sage')]
gowns = ['fallon','penny','piper','florrie','faye','patsy']
# Day, local time, customer, appointment type, stylist, fitting room, status
data = [(0,'09:30',1,'t','a',1,'confirmed'),(0,'10:00',2,'f','b',2,'confirmed'),(0,'12:30',4,'v','b',1,'requested'),(0,'15:00',3,'t','c',2,'confirmed'),
 (1,'10:30',5,'t','a',1,'requested'),(1,'11:00',7,'v','c',2,'confirmed'),(1,'14:00',8,'f','b',1,'confirmed'),
 (2,'09:30',6,'t','b',2,'requested'),(2,'13:30',1,'f','a',1,'confirmed'),(3,'11:00',4,'v','b',1,'confirmed'),
 (3,'14:00',2,'f','c',2,'requested'),(4,'10:00',0,'t','a',1,'confirmed'),(4,'13:00',7,'v','b',2,'requested'),
 (5,'09:00',8,'t','a',1,'confirmed'),(5,'12:00',5,'v','b',1,'confirmed'),(5,'14:30',3,'f','b',2,'requested'),
 (7,'12:00',2,'f','c',2,'requested'),(9,'10:00',7,'t','a',1,'requested'),(15,'11:00',10,'t','a',1,'requested'),
 (-2,'10:30',4,'v','c',1,'attended'),(4,'15:00',1,'v','b',2,'cancelled')]
visits = {}
with store.transaction() as db:
    hours = json.dumps([dict(open=i!=6, **{'from':'09:00','to':'17:00'}) for i in range(7)])
    db.execute("INSERT INTO shops(id,name,slug,email,phone,address,hours,created) VALUES('s','Willow Bridal','willow','hello@willow.example','0161 496 0115','12 Willow Lane, Manchester',?,?)",(hours,store.now()))
    for uid,name in staff:
        db.execute("INSERT INTO users(id,shop_id,role,name,email,created,password) VALUES(?,'s',?,?,?,?,?)",(uid,'owner' if uid=='a' else 'staff',name,name.split()[0].lower()+'@willow.example',store.now(),'demo'))
    for tid,label,duration,guests,colour in types:
        db.execute("INSERT INTO types(id,shop_id,name,duration,guests,colour) VALUES(?,'s',?,?,?,?)",(tid,label,duration,guests,colour))
    for i,g in enumerate(gowns):
        db.execute("INSERT INTO dresses(id,shop_id,name,designer,price,size,description,image,colour,location) VALUES(?,'s',?,?,?,?,?,?,?,?)",
            (g,g.title(),['Maison Iris','Belle & Rue','Atelier Lily'][i%3],(1450+i*80)*100,str(10+i*2),
             ['A soft, sweeping train and a beautifully fitted bodice.','Light-catching detail with a delicate finish.','A romantic silhouette with beautiful movement.'][i%3],g+'.jpg','Ivory','Rail '+str(i+1)))
    for i,name in enumerate(names):
        uid='u'+str(i)
        db.execute("INSERT INTO users(id,shop_id,role,name,email,phone,wedding,created) VALUES(?,'s','bride',?,?,?,?,?)",(uid,name,name.split()[0].lower()+'@example.com','07700 9001%02d'%i,day(140+7*i),store.now()))
        profiles.save_profile(db,uid,'s',dict(budget='£1,500 – £2,200',size=str(10+i%5*2),contact_method='Email',source='Instagram',
            style=['Soft lace, fitted waist and a long train.','Modern satin with simple lines.','A light skirt and delicate straps.'][i%3],comfort='Please leave space for Mum beside the mirror.' if i%3==0 else '',journey=profiles.JOURNEYS[i%4]))
        for g in [gowns[i%6],gowns[(i+1)%6]]:
            db.execute('INSERT INTO favourites VALUES(?,?)',(uid,g))
    for i,(n,tm,person,kind,stylist,room,status) in enumerate(data):
        ident='v'+str(i)
        duration=next(t[2] for t in types if t[0]==kind)
        db.execute("INSERT INTO appointments(id,shop_id,bride_id,staff_id,type_id,date,time,duration,room,guests,status,notes,created) VALUES(?,'s',?,?,?,?,?,?,?,?,?,?,?)",
           (ident,'u'+str(person),stylist,kind,day(n),tm,duration,room,1+person%2,status,['Bringing my mum and sister.','I would love to try a veil too.','Looking for a dress for a summer wedding.'][person%3],store.now()))
        db.execute("INSERT INTO visit_favourites VALUES(?,?)",(ident,gowns[person%6]))
        visits[ident]=dict(date=day(n),time=tm,person=person,kind=kind,staff=stylist,room=room,status=status,duration=duration)
    for i in [9,11]:
        db.execute("INSERT INTO waitlist(id,shop_id,user_id,preferred,notes,created,type_id,guests) VALUES(?,'s',?,?,?,?,?,1)",('w'+str(i),'u'+str(i),'Any weekday after 10 am','Flexible on dates',store.now(),'v'))
    for i in range(3):
        store.queue(db,names[i].split()[0].lower()+'@example.com','Your appointment at Willow Bridal','We look forward to welcoming you. Your fitting room and favourite gowns will be ready for you.', 's','u'+str(i))
    db.execute("UPDATE outbox SET status='sent'")
    store.put(db,'onboarding:s',dict(done=onboarding.KEYS,complete=True))
    store.put(db,'collection-designers:s',['Maison Iris','Belle & Rue','Atelier Lily'])
def request(uid='a',path=shop,**params):
    with store.connect() as db:
        u=db.execute('SELECT * FROM users WHERE id=?',(uid,)).fetchone()
    return SimpleNamespace(state=SimpleNamespace(user=u,session={'csrf':'demo'}),query_params=params,url=SimpleNamespace(path=path))
def page(response):
    body=response.body.decode()
    body=body[body.index('<body'):]
    body=re.sub(r'<script\b[^>]*>.*?</script>|<link\b[^>]*>|<video\b.*?</video>|<p><a href="/static/everyday/guide.mp4".*?</p>','',body,flags=re.S)
    body=re.sub(r'<input[^>]+name="csrf"[^>]*>','',body)
    body=re.sub(r' src="[^"]*/image/([a-z]+)(?:\?[^"]*)?"',r' data-photo="\1"',body)
    body=body.replace('/static/icons.svg#','#').replace('</html>','').replace('Opens in a new tab so you can pause and follow along at your own pace.','Play the guide or open it on YouTube.').replace('https://example.invalid','https://bridebook.ivorydigital.uk')
    return body
def workspace(tab,**query):
    return page(studio.workspace(request(tab=tab,**query)))
def dialog(text,name):
    idx=text.index('<dialog id="'+name+'"')
    return text[idx:text.index('</dialog>',idx)+9]
pages={tab:workspace(tab) for tab in ('brides','dresses','waitlist','messages','settings','website','invoices')}
for i in range(7):
    pages['overview'+str(i)]=workspace('overview',date=day(i))
for i in range(-7,21):
    pages['day'+str(i)]=workspace('diary',view='day',date=day(i))
    if i%7==0:
        for view in ('week','agenda'):
            pages[view+str(i)]=workspace('diary',view=view,date=day(i))
pages['all']=workspace('diary',view='agenda',scope='all')
for ident in visits:
    pages[ident]=dialog(workspace('diary',visit=ident),'visit-details')
    if visits[ident]['status'] in ('confirmed','requested'):
        pages['edit'+ident]=dialog(workspace('diary',edit=ident),'visit-editor')
    pages['brief'+ident]=page(studio.visit_brief(request(),ident))
for i in range(len(names)):
    pages['u'+str(i)]=dialog(workspace('brides',bride='u'+str(i)),'bride-editor')
for step in onboarding.KEYS:
    pages['setup'+step]=page(asyncio.run(onboarding.page(request(step=step))))
pages['readiness']=page(asyncio.run(readiness.page(request())))
pages['book']=page(main.public_booking(request(None,'/book/willow',date=day(1)),'willow'))
pages['customer']=page(main.bride_page(request('u0','/bride')))
with store.connect() as db:
    boutique=db.execute("SELECT * FROM shops").fetchone()
    row=db.execute("SELECT * FROM appointments WHERE id='v11'").fetchone()
pages['move']=page(main.render(request('u0','/bride/move/v11'),'bride-move.html',shop=boutique,visit=row,day=day(4),times=['09:00','12:00'],today=day(0)))
pages['thanks']=page(main.render(request(None,'/book/willow/thanks'),'book.html',success=True,shop=boutique,fee_pending=False)).replace('We’ve queued an email with your visit details.','This is a sample request. No booking or email has been sent.').replace('New customers','In the live app, new customers')
pages['account']=page(main.render(request(),'account.html',shop=boutique))
payload=dict(pages=pages,visits=visits,start=day(0),names=names,staff=staff,types=types,steps=onboarding.KEYS)
raw=json.dumps(payload,ensure_ascii=False,separators=(',',':')).encode()
(HERE/'pages.b64').write_text(base64.b64encode(gzip.compress(raw,mtime=0)).decode(),encoding='ascii')
print(len(pages),'screens and dialogs',len(raw),'bytes uncompressed')
