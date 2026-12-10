import os,re,json,zipfile,io,sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import pytest
os.environ['MAIL_WORKER']='false'
from fastapi.testclient import TestClient
from app import main,store,booking,mail
P='A private test phrase 2026!'
def csrf(r):return re.search(r'name="csrf" value="([^"]+)"',r.text).group(1)
def send(client,path,data,page=None):
 r=client.get(page or path);return client.post(path,data={'csrf':csrf(r),**data},follow_redirects=False)
def login(c,email):return send(c,'/login',{'email':email,'password':P})
@pytest.fixture
def service(tmp_path,monkeypatch):
 for m in (store,main,booking,mail):monkeypatch.setattr(m,'DATA',tmp_path)
 with TestClient(main.app,base_url='https://testserver') as c:
  key=(tmp_path/'bootstrap-token.txt').read_text()
  r=send(c,'/setup',{'setup_key':key,'password':P,'confirm':P});assert r.status_code==303,r.text
  assert login(c,store.ADMIN).status_code==303
  for code in ['willow','rose']:
   r=send(c,'/admin/shop',{'name':code.title()+' Bridal','slug':code,'email':code+'@example.com','owner_name':code.title()+' Owner','owner_email':code+'@example.com'},'/admin?tab=shops');assert r.status_code==303,r.text
  yield c,tmp_path

def set_password(user_id):
 with store.transaction() as c:c.execute('UPDATE users SET password=? WHERE id=?',(store.password_hash(P),user_id))
def owner(code):
 with store.connect() as c:return dict(c.execute("SELECT u.* FROM users u JOIN shops s ON s.id=u.shop_id WHERE s.slug=? AND u.role='owner'",(code,)).fetchone())
def free_day():
 d=booking.today()+timedelta(days=2)
 while d.weekday()==0:d+=timedelta(days=1)
 return d.isoformat()
def make_booking(code='willow',suffix='one'):
 with store.transaction() as c:
  shop=c.execute('SELECT * FROM shops WHERE slug=?',(code,)).fetchone();t=c.execute('SELECT * FROM types WHERE shop_id=? ORDER BY duration DESC',(shop['id'],)).fetchone();day=free_day();times=booking.slots(c,shop,t['id'],day);ident=booking.create_booking(c,shop,{'type_id':t['id'],'date':day,'time':times[0],'name':'Bride '+suffix,'email':suffix+'@example.com','phone':'07700900111','guests':'1','notes':'Public visit notes'});return ident

def test_setup_requires_key_and_never_reopens(service):
 c,path=service
 assert not (path/'bootstrap-token.txt').exists()
 assert c.get('/setup',follow_redirects=False).status_code==303
 with store.connect() as db:
  admin=db.execute("SELECT * FROM users WHERE role='admin'").fetchone();assert admin['email']==store.ADMIN;assert P not in admin['password'];assert store.password_ok(P,admin['password'])
 store.init();assert not (path/'bootstrap-token.txt').exists()
 r=c.get('/admin');assert 'HttpOnly' in c.get('/login').headers.get('set-cookie','') or c.cookies.get('bb_session')

def test_every_admin_and_shop_screen(service):
 c,path=service
 for tab in ['overview','shops','accounts','appointments','invoices','email','activity','system']:
  r=c.get('/admin?tab='+tab);assert r.status_code==200,(tab,r.text[:500]);assert 'Ivory Bridal' in r.text
 with store.connect() as db:sid=db.execute("SELECT id FROM shops WHERE slug='willow'").fetchone()[0]
 for tab in ['diary','brides','dresses','waitlist','settings','website','messages','invoices']:
  r=c.get('/shop?shop='+sid+'&tab='+tab);assert r.status_code==200,(tab,r.text[:500])
 assert c.get('/book/willow').status_code==200

def test_csrf_and_admin_boundary(service):
 c,path=service
 assert c.post('/admin/shop',data={'name':'Bad'},follow_redirects=False).status_code==403
 a=owner('willow');set_password(a['id'])
 with TestClient(main.app,base_url='https://testserver') as own:
  assert login(own,'willow@example.com').status_code==303
  assert own.get('/admin').status_code==403
  with store.connect() as db:b=db.execute("SELECT id FROM shops WHERE slug='rose'").fetchone()[0]
  r=own.get('/shop?shop='+b);assert 'Willow Bridal' in r.text;assert 'Rose Bridal' not in r.text

def test_public_booking_and_bridal_privacy(service):
 c,path=service
 ident=make_booking()
 with store.transaction() as db:
  a=db.execute('SELECT * FROM appointments WHERE id=?',(ident,)).fetchone();u=db.execute('SELECT * FROM users WHERE id=?',(a['bride_id'],)).fetchone();link=store.invite(db,u);db.execute("UPDATE appointments SET staff_notes='Private staff note' WHERE id=?",(ident,))
 with TestClient(main.app,base_url='https://testserver') as bride:
  activation=bride.get('/activate?token='+link.split('token=')[1]);r=bride.post('/activate',data={'csrf':csrf(activation),'token':link.split('token=')[1],'password':P,'confirm':P},follow_redirects=False);assert r.status_code==303
  assert login(bride,u['email']).status_code==303
  assert bride.get('/admin').status_code==403
  assert bride.get('/shop').status_code==403
  visits=bride.get('/api/v1/appointments').json();assert len(visits)==1;assert visits[0]['id']==ident;assert 'staff_notes' not in visits[0]
  page=bride.get('/bride');assert 'Private staff note' not in page.text
  # A guess at another bride's booking cannot be cancelled.
  other=make_booking('rose','other')
  r=send(bride,'/bride/cancel',{'id':other},'/bride');assert r.status_code==404

def test_double_booking_is_transactional(service):
 c,path=service
 def attempt(n):
  try:return make_booking(suffix='race'+str(n))
  except ValueError:return None
 # Force both contenders to request exactly the same time, with one stylist and one room.
 with store.transaction() as db:db.execute("UPDATE shops SET rooms=1 WHERE slug='willow'")
 with store.connect() as db:
  s=db.execute("SELECT * FROM shops WHERE slug='willow'").fetchone();t=db.execute('SELECT * FROM types WHERE shop_id=? ORDER BY duration DESC',(s['id'],)).fetchone();day=free_day();time=booking.slots(db,s,t['id'],day)[0]
 def same(n):
  try:
   with store.transaction() as db:
    s=db.execute("SELECT * FROM shops WHERE slug='willow'").fetchone();return booking.create_booking(db,s,{'type_id':t['id'],'date':day,'time':time,'name':'Race bride','email':f'race{n}@example.com','phone':'07700900111','guests':'0'})
  except ValueError:return None
 with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(same,[1,2]))
 assert sum(bool(r) for r in results)==1

def test_public_form_does_not_overwrite_existing_profile(service):
 c,path=service
 with TestClient(main.app,base_url='https://testserver') as public:
  p=public.get('/book/willow');assert 'Content-Security-Policy' in p.headers;assert 'X-Frame-Options' not in p.headers
  with store.connect() as db:
   s=db.execute("SELECT * FROM shops WHERE slug='willow'").fetchone();t=db.execute('SELECT * FROM types WHERE shop_id=? LIMIT 1',(s['id'],)).fetchone();day=free_day();time=booking.slots(db,s,t['id'],day)[0]
  d={'type_id':t['id'],'date':day,'time':time,'name':'Original Name','email':'public@example.com','phone':'07700900111','privacy':'on','guests':'1'}
  r=public.post('/book/willow',data={'csrf':csrf(p),**d});assert r.status_code==200 and 'Your request is with us' in r.text
  with store.connect() as db:
   s=db.execute("SELECT * FROM shops WHERE slug='willow'").fetchone();newtime=booking.slots(db,s,t['id'],day)[-1]
  d.update(name='Unverified edit',phone='09999999999',time=newtime)
  r=public.post('/book/willow',data={'csrf':csrf(public.get('/book/willow')),**d});assert r.status_code==200
  with store.connect() as db:u=db.execute("SELECT * FROM users WHERE email='public@example.com'").fetchone();assert u['name']=='Original Name';assert u['phone']=='07700900111'

def test_smtp_secret_and_pdf_invoice(service,monkeypatch):
 c,path=service
 r=send(c,'/admin/smtp',{'host':'smtp.example.com','port':'587','security':'starttls','username':store.ADMIN,'smtp_password':'fake-smtp-secret-for-test','from_email':store.ADMIN,'enabled':'on'},'/admin?tab=email');assert r.status_code==303
 page=c.get('/admin?tab=email');assert 'fake-smtp-secret-for-test' not in page.text
 with store.connect() as db:
  conf=store.settings(db,'smtp');assert 'fake-smtp-secret-for-test' not in conf['password'];assert store.cipher().decrypt(conf['password'].encode()).decode()=='fake-smtp-secret-for-test';s=db.execute("SELECT * FROM shops WHERE slug='willow'").fetchone()
 r=send(c,'/admin/invoice',{'shop_id':s['id'],'description':'Monthly bridal booking service','amount':'12.50','due':free_day()},'/admin?tab=invoices');assert r.status_code==303
 with store.connect() as db:invoice=db.execute('SELECT * FROM invoices').fetchone();assert invoice['amount']==1250
 assert c.get('/admin/invoice/'+invoice['id']).content.startswith(b'%PDF')
 r=send(c,'/admin/invoice-action',{'id':invoice['id'],'action':'issue'},'/admin?tab=invoices');assert r.status_code==303
 assert send(c,'/admin/invoice-action',{'id':invoice['id'],'action':'issue'},'/admin?tab=invoices').status_code==400
 delivered=[];monkeypatch.setattr(mail,'deliver',lambda row,conf:delivered.append(dict(row)))
 for _ in range(5):mail.tick()
 assert any(r['invoice_id']==invoice['id'] for r in delivered)
 assert send(c,'/admin/invoice-action',{'id':invoice['id'],'action':'paid'},'/admin?tab=invoices').status_code==303

def test_backup_and_exports(service):
 c,path=service;make_booking()
 r=send(c,'/admin/backup',{},'/admin?tab=system');assert r.status_code==200
 with zipfile.ZipFile(io.BytesIO(r.content)) as z:
  assert {'bridebook.sqlite3','secret.key'}<=set(z.namelist());assert 'bootstrap-token.txt' not in z.namelist();target=path/'test-restore.sqlite3';target.write_bytes(z.read('bridebook.sqlite3'))
 with sqlite3.connect(target) as db:assert db.execute('PRAGMA integrity_check').fetchone()[0]=='ok';assert db.execute('SELECT count(*) FROM shops').fetchone()[0]==2
 exported=c.get('/admin/export?kind=users');assert exported.status_code==200;assert 'password' not in exported.text;assert 'willow@example.com' in exported.text

def test_suspended_shop_blocks_public_and_private(service):
 c,path=service;a=owner('willow');set_password(a['id'])
 with TestClient(main.app,base_url='https://testserver') as own:
  assert login(own,a['email']).status_code==303
  with store.transaction() as db:db.execute('UPDATE shops SET active=0 WHERE id=?',(a['shop_id'],))
  assert own.get('/shop',follow_redirects=False).status_code==303
  assert c.get('/book/willow').status_code==404

def test_browser_null_origin_still_requires_csrf(service):
 c,path=service;p=c.get('/admin?tab=email')
 r=c.post('/admin/test-email',data={'csrf':csrf(p),'recipient':store.ADMIN},headers={'Origin':'null'},follow_redirects=False);assert r.status_code==303
 r=c.post('/admin/test-email',data={'recipient':store.ADMIN},headers={'Origin':'null'});assert r.status_code==403
 r=c.post('/admin/test-email',data={'csrf':csrf(p),'recipient':store.ADMIN},headers={'Origin':'https://evil.example'});assert r.status_code==403
 r=c.post('/admin/test-email',data={'csrf':'非ascii','recipient':store.ADMIN});assert r.status_code==403

def test_request_size_is_limited(service):
 c,path=service
 r=c.post('/login',content=b'x'*(6*1024*1024+1),headers={'Content-Type':'application/x-www-form-urlencoded'});assert r.status_code==413

def test_owner_cannot_read_other_shop_invoice(service):
 c,path=service
 with store.connect() as db:s=db.execute("SELECT * FROM shops WHERE slug='rose'").fetchone()
 assert send(c,'/admin/invoice',{'shop_id':s['id'],'description':'Service','amount':'15.00','due':free_day()},'/admin?tab=invoices').status_code==303
 with store.connect() as db:i=db.execute('SELECT * FROM invoices').fetchone()
 assert send(c,'/admin/invoice-action',{'id':i['id'],'action':'issue'},'/admin?tab=invoices').status_code==303
 u=owner('willow');set_password(u['id'])
 with TestClient(main.app,base_url='https://testserver') as own:
  login(own,u['email']);assert own.get('/shop/invoice/'+i['id']+'?shop='+s['id']).status_code==404

def test_cancel_removes_unsent_appointment_messages(service):
 c,path=service;ident=make_booking()
 with store.connect() as db:a=db.execute('SELECT * FROM appointments WHERE id=?',(ident,)).fetchone()
 r=send(c,'/shop/appointment-action',{'shop_id':a['shop_id'],'id':ident,'action':'confirmed'},'/shop?shop='+a['shop_id']);assert r.status_code==303
 r=send(c,'/shop/appointment-action',{'shop_id':a['shop_id'],'id':ident,'action':'cancelled'},'/shop?shop='+a['shop_id']);assert r.status_code==303
 with store.connect() as db:queued=db.execute("SELECT * FROM outbox WHERE appointment_id=? AND status='queued'",(ident,)).fetchall();assert len(queued)==1;assert 'cancelled' in queued[0]['subject']

def test_first_setup_key_cannot_be_guessed(tmp_path,monkeypatch):
 for m in (store,main,booking,mail):monkeypatch.setattr(m,'DATA',tmp_path)
 with TestClient(main.app,base_url='https://testserver') as c:
  p=c.get('/setup');r=c.post('/setup',data={'csrf':csrf(p),'setup_key':'wrong','password':P,'confirm':P});assert r.status_code==403
  with store.connect() as db:assert db.execute("SELECT count(*) FROM users WHERE role='admin'").fetchone()[0]==0
