import os,re,json,zipfile,io,sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import pytest
os.environ['MAIL_WORKER']='false'
os.environ['BACKUP_WORKER']='false'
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
  assert 'Administrator sign-in.' in own.get('/admin',follow_redirects=False).text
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

def named_login(c,slug,address,password=P):
 return send(c,'/shop/'+slug,{'email':address,'password':password})

def test_shop_portal_ignores_admin_and_keeps_both_sessions(service):
 c,path=service;u=owner('willow');set_password(u['id'])
 p=c.get('/shop/willow');assert p.status_code==200
 assert 'SHOP &amp; STAFF SIGN IN' in p.text and 'Willow Bridal' in p.text
 assert 'Your overview' not in p.text and 'PLATFORM ADMIN' not in p.text
 admin_cookie=c.cookies.get('bb_session')
 response=named_login(c,'willow',u['email']);assert response.status_code==303;assert response.headers['location']=='/shop/willow/onboarding'
 workspace=c.get('/shop/willow');assert 'Appointment diary' in workspace.text and 'PLATFORM ADMIN' not in workspace.text
 assert c.get('/admin').status_code==200 and c.cookies.get('bb_session')==admin_cookie
 # All forms and private navigation stay inside the named workspace.
 assert 'action="/shop/willow/settings"' in c.get('/shop/willow?tab=settings').text
 assert 'href="/shop/willow/account"' in workspace.text
 settings=c.get('/shop/willow/account');assert u['email'] in settings.text and store.ADMIN not in settings.text
 response=send(c,'/shop/willow/logout',{},'/shop/willow');assert response.status_code==303;assert response.headers['location']=='/shop/willow'
 assert 'SHOP &amp; STAFF SIGN IN' in c.get('/shop/willow').text
 assert c.get('/admin').status_code==200 and c.cookies.get('bb_session')==admin_cookie

def test_platform_credentials_cannot_sign_in_to_shop(service):
 c,path=service
 response=named_login(c,'willow',store.ADMIN);assert response.status_code==401
 assert 'Your overview' not in response.text
 assert c.get('/admin').status_code==200

def test_shop_cookies_and_writes_cannot_cross_boutiques(service):
 c,path=service;u=owner('willow');set_password(u['id'])
 assert named_login(c,'willow',u['email']).status_code==303
 assert 'SHOP &amp; STAFF SIGN IN' in c.get('/shop/rose').text
 assert named_login(c,'rose',u['email']).status_code==401
 # A valid token from another shop cannot authorise a form here.
 token=csrf(c.get('/shop/willow'))
 assert c.post('/shop/rose/appointment',data={'csrf':token},follow_redirects=False).status_code==303
 assert c.get('/shop/rose/api/me').status_code==401
 with store.connect() as db:b=db.execute("SELECT id FROM shops WHERE slug='rose'").fetchone()[0]
 a_cookie=c.cookies.get('bb_shop_'+u['shop_id'])
 c.cookies.set('bb_shop_'+b,a_cookie,domain='testserver.local',path='/shop')
 assert 'SHOP &amp; STAFF SIGN IN' in c.get('/shop/rose').text
 # The scoped API resolves the actual owner while the admin cookie is retained.
 assert c.get('/shop/willow/api/me').json()['id']==u['id']

def test_owner_activation_redirects_to_shop_with_admin_signed_in(service):
 c,path=service;u=owner('willow')
 with store.transaction() as db:link=store.invite(db,u)
 token=link.split('token=')[1];page=c.get('/activate?token='+token)
 response=c.post('/activate',data={'csrf':csrf(page),'token':token,'password':P,'confirm':P},follow_redirects=False)
 assert response.status_code==303 and response.headers['location']=='/shop/willow?created=1'
 assert 'SHOP &amp; STAFF SIGN IN' in c.get(response.headers['location']).text
 assert 'Your overview' in c.get('/admin').text

def test_admin_shortcuts_and_nested_actions_use_named_paths(service):
 c,path=service;u=owner('willow')
 response=c.get('/shop?shop='+u['shop_id'],follow_redirects=False)
 assert response.headers['location']=='/admin/shops/willow?tab=overview'
 page=c.get('/admin/shops/willow');assert 'Admin managing Willow Bridal' in page.text
 assert 'href="/admin/shops/willow?tab=settings"' in page.text
 response=send(c,'/admin/shops/willow/type',{'name':'Accessories','duration':'60','guests':'2'},'/admin/shops/willow?tab=settings')
 assert response.status_code==303 and response.headers['location'].startswith('/admin/shops/willow?')
 assert 'href="/shop/willow"' in c.get('/admin?tab=shops').text

def test_shop_scoped_password_recovery_does_not_target_admin(service):
 c,path=service
 before=None
 with store.connect() as db:before=db.execute('SELECT count(*) FROM outbox').fetchone()[0]
 response=send(c,'/shop/willow/forgot',{'email':store.ADMIN});assert response.status_code==200
 with store.connect() as db:assert db.execute('SELECT count(*) FROM outbox').fetchone()[0]==before
 assert c.get('/admin').status_code==200

def test_same_email_admin_and_owner_select_the_correct_portal(service):
 c,path=service;u=owner('willow')
 with store.transaction() as db:db.execute('UPDATE users SET email=?,password=? WHERE id=?',(store.ADMIN,store.password_hash(P),u['id']))
 with TestClient(main.app,base_url='https://testserver') as both:
  assert login(both,store.ADMIN).headers['location']=='/admin'
  assert named_login(both,'willow',store.ADMIN).headers['location']=='/shop/willow/onboarding'
  assert both.get('/api/v1/me').json()['role']=='admin'
  assert both.get('/shop/willow/api/me').json()['role']=='owner'

# Studio release: persistent data, booking rules and tenant boundaries.
def shop_type(db,code='willow'):
 s=db.execute('SELECT * FROM shops WHERE slug=?',(code,)).fetchone()
 return s,db.execute('SELECT * FROM types WHERE shop_id=? ORDER BY duration DESC',(s['id'],)).fetchone()

def test_upgrade_preserves_legacy_data_and_takes_one_snapshot(service):
 c,path=service;ident=make_booking()
 with store.transaction() as db:
  db.execute('PRAGMA user_version=1');before=dict(db.execute('SELECT * FROM appointments WHERE id=?',(ident,)).fetchone());admin_hash=db.execute("SELECT password FROM users WHERE role='admin'").fetchone()[0]
 from app.migrations import migrate
 key=(path/'secret.key').read_bytes();migrate(store.connect,path);migrate(store.connect,path)
 backups=list((path/'backups').glob('schema-*-before-v2-*.sqlite3'));assert len(backups)==1
 with sqlite3.connect(backups[0]) as old:assert old.execute('SELECT id FROM appointments').fetchone()[0]==ident
 with store.connect() as db:
  assert dict(db.execute('SELECT * FROM appointments WHERE id=?',(ident,)).fetchone())==before
  assert db.execute("SELECT password FROM users WHERE role='admin'").fetchone()[0]==admin_hash
  assert db.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
 assert key==(path/'secret.key').read_bytes()

def test_exclusive_booking_blocks_other_staff_and_rooms(service):
 c,path=service
 with store.transaction() as db:
  s,t=shop_type(db);db.execute("INSERT INTO users(id,email,name,role,shop_id,created) VALUES('extra','extra@example.com','Extra stylist','staff',?,?)",(s['id'],store.now()));db.execute('UPDATE types SET exclusive=1 WHERE id=?',(t['id'],));s,t=shop_type(db);d=free_day()
  ident=booking.create_booking(db,s,{'type_id':t['id'],'date':d,'time':'09:00','name':'Exclusive Bride','email':'exclusive@example.com','phone':'07700900111'})
  assert db.execute('SELECT exclusive FROM appointments WHERE id=?',(ident,)).fetchone()[0]==1
  assert booking.available(db,s,t['id'],d,'09:00','extra')==[]
  assert booking.available(db,s,t['id'],d,'12:00','extra')

def test_weekday_rules_sunday_guests_and_auto_confirmation(service):
 c,path=service
 with store.transaction() as db:
  s,t=shop_type(db);day=booking.today()+timedelta(days=1)
  while day.weekday()!=6:day+=timedelta(days=1)
  d=day.isoformat();db.execute('UPDATE types SET days=?,sunday_extra=2,guests=1 WHERE id=?',('[6]',t['id']));db.execute('UPDATE shops SET auto_confirm=1 WHERE id=?',(s['id'],));s,t=shop_type(db)
  ident=booking.create_booking(db,s,{'type_id':t['id'],'date':d,'time':'09:00','name':'Sunday Bride','email':'sunday@example.com','phone':'07700900111','guests':'3'})
  assert db.execute('SELECT status FROM appointments WHERE id=?',(ident,)).fetchone()[0]=='confirmed'
  assert booking.guest_limit(t,d)==3
  assert booking.slots(db,s,t['id'],(day+timedelta(days=2)).isoformat())==[]
 assert c.get('/book/willow/thanks').status_code==200
 assert 'Your visit is confirmed.' in c.get('/book/willow/thanks').text

def test_rich_profile_manual_waitlist_and_preparation(service):
 c,path=service;root='/admin/shops/willow'
 r=send(c,root+'/profile',{'name':'=Test bride','email':'rich@example.com','phone':'07700900111','budget':'£1800','size':'14','style':'A line','journey':'Shortlisting','comfort':'Step-free access','private_notes':'Private profile note'},root+'?tab=brides');assert r.status_code==303,r.text
 with store.connect() as db:b=db.execute("SELECT * FROM users WHERE email='rich@example.com'").fetchone();s,t=shop_type(db)
 r=send(c,root+'/waitlist-add',{'bride_id':b['id'],'type_id':t['id'],'from_date':free_day(),'to_date':free_day(),'guests':'1','preferred':'Morning'},root+'?tab=waitlist');assert r.status_code==303,r.text
 with store.connect() as db:w=db.execute('SELECT * FROM waitlist').fetchone()
 r=send(c,root+'/appointment',{'bride_id':b['id'],'type_id':t['id'],'date':free_day(),'time':'09:00','wait_id':w['id'],'guests':'1','status':'confirmed'},root);assert r.status_code==303,r.text
 with store.connect() as db:a=db.execute('SELECT * FROM appointments WHERE bride_id=?',(b['id'],)).fetchone();assert db.execute('SELECT status FROM waitlist').fetchone()[0]=='booked'
 r=send(c,root+'/preparation',{'id':a['id'],'notes_read':'on','gowns_ready':'on','staff_notes':'Private visit note'},root+'?visit='+a['id']);assert r.status_code==303,r.text
 detail=c.get(root+'?visit='+a['id']);assert '£1800' in detail.text and 'Private visit note' in detail.text
 assert c.get(root+'/appointment/'+a['id']+'/brief').status_code==200
 ics=c.get(root+'/appointment/'+a['id']+'/calendar');assert 'BEGIN:VEVENT' in ics.text;assert 'Private visit note' not in ics.text;assert b['email'] not in ics.text
 assert "'=Test bride" in c.get(root+'/export/brides').text

def test_new_endpoints_reject_cross_shop_identifiers(service):
 c,path=service;a=make_booking('rose');b=make_booking('willow');root='/admin/shops/willow'
 with store.connect() as db:foreign=dict(db.execute('SELECT * FROM appointments WHERE id=?',(a,)).fetchone());sid=db.execute("SELECT id FROM shops WHERE slug='rose'").fetchone()[0]
 for url in ['?visit='+a,'?edit='+a,'?bride='+foreign['bride_id'],'/appointment/'+a+'/brief','/appointment/'+a+'/calendar','/availability?exclude='+a]:assert c.get(root+url).status_code==404,url
 for action,data in [('preparation',{'id':a}),('appointment-edit',{'id':a}),('profile',{'id':foreign['bride_id']}),('message-action',{'id':'foreign'}),('waitlist-invite',{'id':'foreign'})]:assert send(c,root+'/'+action,data,root).status_code==404,action
 assert send(c,root+'/compose',{'bride_id':foreign['bride_id'],'subject':'Hello','body':'Private'},root).status_code==400


def test_unverified_request_keeps_profile_and_global_favourites(service):
 c,path=service
 with store.transaction() as db:
  s,t=shop_type(db);db.execute("INSERT INTO dresses(id,shop_id,name,designer,price,size,description,image,active) VALUES('gown',?,'Willow','Test',100000,'12','','',1)",(s['id'],));d={'type_id':t['id'],'date':free_day(),'time':'09:00','name':'Original','email':'profile@example.com','phone':'07700900111','budget':'1800','dress_ids':['gown']};ident=booking.create_booking(db,s,d)
  d.update(time='14:00',name='Unverified',budget='5',dress_ids=[]);booking.create_booking(db,s,d)
  b=db.execute('SELECT bride_id FROM appointments WHERE id=?',(ident,)).fetchone()[0]
  from app.profiles import profile
  assert profile(db,b)['budget']=='1800';assert db.execute('SELECT count(*) FROM favourites WHERE user_id=?',(b,)).fetchone()[0]==1


def test_failed_edit_rolls_back_and_keeps_original_slot(service):
 c,path=service;ident=make_booking();root='/admin/shops/willow'
 with store.connect() as db:a=dict(db.execute('SELECT * FROM appointments WHERE id=?',(ident,)).fetchone())
 r=c.post(root+'/appointment-edit',data={'csrf':csrf(c.get(root)),'id':ident,'date':a['date'],'time':'03:00','type_id':a['type_id'],'guests':'1'},headers={'Accept':'application/json'});assert r.status_code==400;assert 'error' in r.json()
 with store.connect() as db:assert dict(db.execute('SELECT * FROM appointments WHERE id=?',(ident,)).fetchone())==a


def test_email_history_hides_account_links_and_billing(service):
 c,path=service;make_booking();root='/admin/shops/willow'
 with store.transaction() as db:s,t=shop_type(db);store.queue(db,'bride@example.com','Account secret','Open /activate?token=hidden',s['id'],category='account');store.queue(db,'owner@example.com','Billing secret','Private amount',s['id'],category='billing')
 page=c.get(root+'?tab=messages');assert 'Account secret' not in page.text;assert 'Billing secret' not in page.text;assert 'token=' not in page.text;assert '[Private account link sent to the recipient]' in page.text


def test_overlapping_layout_keeps_both_visits_clickable():
 from app.planner import place_events
 visits=[{'id':'a','time':'09:00','duration':120},{'id':'b','time':'09:30','duration':60},{'id':'c','time':'12:00','duration':60}]
 rows={r['id']:r for r in place_events(visits,8*60)}
 assert rows['a']['left']!=rows['b']['left'];assert rows['a']['width']==50;assert rows['c']['width']==100


def test_public_availability_rejects_private_types(service):
 c,path=service
 with store.transaction() as db:s,t=shop_type(db);db.execute('UPDATE types SET public=0 WHERE id=?',(t['id'],))
 assert c.get('/book/willow/availability',params={'type_id':t['id'],'date':free_day()}).json()['times']==[]
 with store.transaction() as db:
  s,t=shop_type(db)
  with pytest.raises(ValueError):booking.create_booking(db,s,{'type_id':t['id'],'date':free_day(),'time':'09:00','name':'Private','email':'private@example.com','phone':'07700900111'})


def test_actual_v1_schema_migrates_without_losing_records(tmp_path,monkeypatch):
 monkeypatch.setattr(store,'DATA',tmp_path);tmp_path.mkdir(exist_ok=True)
 with store.connect() as db:
  db.executescript(store.SCHEMA);db.execute("INSERT INTO users(id,email,name,password,role,created) VALUES('legacy-admin','admin@ivorydigital.uk','Mark','unchanged-hash','admin',1)");db.execute('PRAGMA user_version=1');db.commit()
 store.init()
 with store.connect() as db:
  assert db.execute('SELECT password FROM users').fetchone()[0]=='unchanged-hash'
  assert db.execute('SELECT job_title FROM users').fetchone()[0]=='Bridal stylist'
  assert db.execute('PRAGMA user_version').fetchone()[0]==5
 assert len(list((tmp_path/'backups').glob('schema-*-before-v2-*.sqlite3')))==1


def test_smtp_builds_complete_admin_and_boutique_messages(service,monkeypatch):
 c,path=service;sent=[]
 class SMTP:
  def __init__(self,*args,**kwargs):pass
  def ehlo(self):pass
  def starttls(self,**kwargs):pass
  def send_message(self,msg):sent.append(msg)
  def quit(self):pass
 monkeypatch.setattr(mail.smtplib,'SMTP',SMTP)
 with store.transaction() as db:
  s,t=shop_type(db);store.queue(db,'admin@example.com','Admin test','Test body');store.queue(db,'bride@example.com','Boutique test','Bride body',s['id']);rows=db.execute("SELECT * FROM outbox WHERE subject IN ('Admin test','Boutique test') ORDER BY subject").fetchall()
 for row in rows:mail.deliver(row,{'from_email':'admin@ivorydigital.uk','security':'starttls','host':'smtp.test','port':587})
 assert len(sent)==2
 assert sent[0]['To']=='admin@example.com';assert sent[0]['Subject']=='Admin test';assert 'Test body' in sent[0].get_content()
 assert sent[1]['Reply-To']=='willow@example.com';assert sent[1]['To']=='bride@example.com';assert 'Willow Bridal' in sent[1]['From']


def test_reminders_use_shop_timing_and_queue_only_once(service,monkeypatch):
 c,path=service;ident=make_booking()
 with store.transaction() as db:
  db.execute("UPDATE appointments SET status='confirmed' WHERE id=?",(ident,));a=db.execute('SELECT * FROM appointments WHERE id=?',(ident,)).fetchone();db.execute('UPDATE shops SET reminder_hours=48 WHERE id=?',(a['shop_id'],))
 at=int(booking.local_visit(a['date'],a['time']).timestamp())-36*3600;monkeypatch.setattr(mail,'now',lambda:at)
 mail.tick();mail.tick()
 with store.connect() as db:assert db.execute("SELECT count(*) FROM outbox WHERE appointment_id=? AND category='reminder'",(ident,)).fetchone()[0]==1

def test_dedicated_admin_entry_login_logout_and_shop_isolation(service):
 c,_=service
 u=owner('willow');set_password(u['id'])
 with TestClient(main.app,base_url='https://testserver') as client:
  page=client.get('/admin',follow_redirects=False)
  assert page.status_code==200 and 'Administrator sign-in.' in page.text
  assert 'action="/admin"' in page.text and 'name="shop"' not in page.text
  assert 'PLATFORM ADMINISTRATOR' in page.text
  assert client.get('/admin?tab=shops',follow_redirects=False).status_code==200
  assert client.get('/admin/export?kind=users',follow_redirects=False).headers['location']=='/admin'
  assert client.post('/admin',data={'email':store.ADMIN,'password':P}).status_code==403
  bad=send(client,'/admin',{'email':store.ADMIN,'password':'incorrect password'})
  assert bad.status_code==401 and 'administrator email or password' in bad.text
  assert send(client,'/admin',{'email':u['email'],'password':P}).status_code==401
  assert 'bb_session' not in client.cookies
  # A boutique's independent session cannot authorize platform administration.
  assert send(client,'/shop/willow',{'email':u['email'],'password':P},'/shop/willow').status_code==303
  assert 'Administrator sign-in.' in client.get('/admin').text
  response=send(client,'/admin',{'email':store.ADMIN,'password':P})
  assert response.status_code==303 and response.headers['location']=='/admin'
  assert 'HttpOnly' in response.headers['set-cookie']
  assert client.get('/admin?tab=shops').status_code==200
  assert client.get('/shop/willow').status_code==200
  response=send(client,'/logout',{},'/admin')
  assert response.headers['location']=='/admin'
  assert 'Administrator sign-in.' in client.get('/admin').text
  assert 'Appointment diary' in client.get('/shop/willow').text
