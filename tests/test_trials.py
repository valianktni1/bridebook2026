import re,json
from datetime import timedelta
from fastapi.testclient import TestClient
from test_service import service,send,csrf,login,owner,set_password,P,make_booking
from app import store,main,mail,trials,booking

def smtp_ready():
 with store.transaction() as c:store.put(c,'smtp',{'enabled':True,'host':'test.invalid','from_email':'sales@example.com'})
def signup(c,address='trial@example.com',name='Rose Owner',boutique='Rose Boutique'):
 return send(c,'/signup',{'email':address,'name':name,'boutique':boutique,'password':P,'confirm':P,'privacy':'on'},'/signup')
def activate(c,address='trial@example.com'):
 r=signup(c,address);assert r.status_code==303,r.text
 with store.connect() as db:return dict(db.execute('SELECT s.* FROM shops s JOIN boutique_trials t ON t.shop_id=s.id WHERE t.email=?',(address,)).fetchone())

def test_instant_signup_starts_trial_once_and_signs_into_private_setup(service):
 c,_=service
 r=signup(c);assert r.status_code==303 and r.headers['location'].endswith('/onboarding')
 assert c.get(r.headers['location']).status_code==200
 with store.connect() as db:
  t=dict(db.execute('SELECT * FROM boutique_trials').fetchone());s=dict(db.execute('SELECT * FROM shops WHERE id=?',(t['shop_id'],)).fetchone());assert t['expires']-t['started']==30*86400
  assert db.execute('SELECT count(*) FROM types WHERE shop_id=?',(s['id'],)).fetchone()[0]==3
  u=db.execute('SELECT * FROM users WHERE shop_id=?',(s['id'],)).fetchone();assert store.password_ok(P,u['password']);assert P not in u['password']
  message=db.execute("SELECT body FROM outbox WHERE category='trial'").fetchone()[0];assert '/shop/'+s['slug'] in message and P not in message
 with TestClient(main.app,base_url='https://testserver') as client:
  r=send(client,'/shop/'+s['slug'],{'email':'trial@example.com','password':P},'/shop/'+s['slug']);assert r.headers['location'].endswith('/onboarding')
  assert 'Administrator sign-in.' in client.get('/admin',follow_redirects=False).text
  other=client.get('/shop/willow');assert 'SHOP &amp; STAFF SIGN IN' in other.text and 'Appointment diary' not in other.text
 assert signup(c).status_code==400
 with store.connect() as db:assert db.execute('SELECT count(*) FROM boutique_trials').fetchone()[0]==1

def test_signup_abuse_invalid_password_and_no_email_wait(service):
 c,_=service
 # SMTP can be unavailable without blocking an owner's access to their new trial.
 s=activate(c);assert c.get('/shop/'+s['slug']+'/onboarding').status_code==200
 assert c.post('/signup',data={'email':'bad@example.com'}).status_code==403
 assert send(c,'/signup',{'name':'Bot','boutique':'Bot','email':'bot@example.com','privacy':'on','company':'spam'}).status_code==400
 bad={'email':'bad@example.com','name':'A','boutique':'Bad','password':'short','confirm':'short','privacy':'on'}
 assert send(c,'/signup',bad).status_code==400
 with store.connect() as db:assert db.execute("SELECT count(*) FROM users WHERE email='bad@example.com'").fetchone()[0]==0
 assert signup(c,'limited@example.com').status_code==303
 assert signup(c,'limited@example.com').status_code==400
 assert signup(c,'limited@example.com').status_code==400
 assert signup(c,'limited@example.com').status_code==429

def test_signup_welcome_shows_once_without_authentication_or_extra_mail(service):
 c,_=service
 assert 'signup-welcome' not in c.get('/signup').text
 result=signup(c,'hello@example.com')
 assert result.status_code==303
 link=result.headers['location']
 assert link.endswith('/onboarding') and '?' not in link
 assert 'hello@example.com' not in result.headers.get('set-cookie','')
 first=c.get(link)
 assert first.status_code==200 and 'id="signup-welcome"' in first.text
 assert 'Thank you for joining Ivory Bridal!' in first.text and '<bdi>hello@example.com</bdi>' in first.text
 assert '<strong>If it hasn’t arrived after a minute or so, please check your spam or junk folder.</strong>' in first.text
 assert 'Continue setup' in first.text and 'data-profile' in first.text
 assert 'ib_welcome' not in c.cookies
 assert 'signup-welcome' not in c.get(link).text
 assert 'signup-welcome' not in c.get('/admin/shops/willow/onboarding').text
 c.cookies.clear()
 assert login(c,'hello@example.com').status_code==303
 assert 'signup-welcome' not in c.get(link).text
 with store.connect() as db:
  messages=db.execute("SELECT body FROM outbox WHERE recipient='hello@example.com'").fetchall()
  assert len(messages)==1 and '/activate?' not in messages[0]['body']
  assert link.removesuffix('/onboarding') in messages[0]['body']

def test_signup_welcome_is_scoped_to_the_new_session(service):
 c,_=service
 result=signup(c,'one@example.com')
 link=result.headers['location']
 marker=c.cookies.get('ib_welcome')
 assert marker and 'signup-welcome' not in c.get('/admin/shops/willow/onboarding').text
 c.cookies.clear()
 assert login(c,'one@example.com').status_code==303
 c.cookies.set('ib_welcome',marker,path=link)
 assert 'signup-welcome' not in c.get(link).text
 duplicate=signup(c,'one@example.com')
 assert duplicate.status_code==400 and 'signup-welcome' not in duplicate.text
 assert 'ib_welcome' not in duplicate.headers.get('set-cookie','')

def test_checkin_is_once_only_has_price_and_mark_reply_to_and_expires(service,monkeypatch):
 c,_=service;smtp_ready();s=activate(c)
 with store.transaction() as db:
  t=dict(db.execute('SELECT * FROM boutique_trials WHERE shop_id=?',(s['id'],)).fetchone())
 monkeypatch.setattr(trials,'now',lambda:t['expires']-7*86400-1)
 with store.transaction() as db:trials.tick(db)
 with store.connect() as db:assert db.execute("SELECT count(*) FROM outbox WHERE category='trial-checkin'").fetchone()[0]==0
 monkeypatch.setattr(trials,'now',lambda:t['expires']-7*86400)
 with store.transaction() as db:trials.tick(db);trials.tick(db)
 with store.connect() as db:
  rows=db.execute("SELECT * FROM outbox WHERE category='trial-checkin'").fetchall();assert len(rows)==1
  body=rows[0]['body'];assert '£20 a month' in body and 'no automatic charge' in body.lower() and 'priced separately' in body
  assert s['slug']+'/trial' in body
 monkeypatch.setattr(trials,'now',lambda:t['expires'])
 with store.transaction() as db:trials.tick(db)
 with store.connect() as db:assert db.execute("SELECT status FROM outbox WHERE category='trial-checkin'").fetchone()[0]=='cancelled'


def test_expiry_is_read_only_public_form_closed_admin_can_continue(service,monkeypatch):
 c,_=service;smtp_ready();s=activate(c);root='/shop/'+s['slug']
 with store.transaction() as db:db.execute('UPDATE boutique_trials SET expires=? WHERE shop_id=?',(store.now()-1,s['id']))
 with TestClient(main.app,base_url='https://testserver') as client:
  send(client,root,{'email':'trial@example.com','password':P},root)
  assert client.get(root).status_code==200
  assert client.get(root+'/export/brides').status_code==200
  assert client.get('/book/'+s['slug']).status_code==503
  assert client.get('/book/'+s['slug']+'/availability').status_code==503
  r=send(client,root+'/type',{'name':'Bad write','duration':60},root);assert r.status_code==403
  r=send(client,root+'/trial',{'note':'Please add my custom workflow'},root+'/trial');assert r.status_code==303
  assert send(client,root+'/trial',{},root+'/trial').status_code==303
  with store.connect() as db:assert db.execute("SELECT count(*) FROM outbox WHERE subject='Boutique trial — continuation requested'").fetchone()[0]==1
  assert send(client,'/admin/trial',{'shop_id':s['id'],'action':'activate','confirm':'on'},root).status_code==303
  with store.connect() as db:assert trials.status(db,s['id'])['state']=='trial'
 assert c.get('/admin?tab=trials').status_code==200
 assert send(c,'/admin/trial',{'shop_id':s['id'],'action':'activate'},'/admin?tab=trials').status_code==400
 assert send(c,'/admin/trial',{'shop_id':s['id'],'action':'activate','confirm':'on'},'/admin?tab=trials').status_code==303
 assert c.get('/book/'+s['slug']).status_code==200
 with store.connect() as db:assert trials.status(db,s['id'])['state']=='active'
 # Existing manual boutiques remain unrestricted and have no trial countdown.
 with store.connect() as db:assert trials.status(db,owner('willow')['shop_id']) is None


def test_expiry_rechecked_in_booking_transaction_and_extension_does_not_resend(service,monkeypatch):
 c,_=service;smtp_ready();s=activate(c)
 with store.transaction() as db:
  db.execute('UPDATE boutique_trials SET expires=?,reminded=1 WHERE shop_id=?',(store.now()-1,s['id']))
  import pytest
  with pytest.raises(main.HTTPException):booking.create_booking(db,s,{})
 assert send(c,'/admin/trial',{'shop_id':s['id'],'action':'extend','extension_days':'14','confirm':'on'},'/admin?tab=trials').status_code==303
 with store.connect() as db:
  t=trials.status(db,s['id']);assert not t['expired'];assert t['reminded']==1
 assert send(c,'/admin/trial',{'shop_id':s['id'],'action':'pause','confirm':'on'},'/admin?tab=trials').status_code==303
 assert c.get('/book/'+s['slug']).status_code==503

def test_trial_checkin_comes_from_mark_and_replies_go_to_mark(service,monkeypatch):
 c,_=service;captured=[]
 class SMTP:
  def __init__(self,*args,**kwargs):pass
  def send_message(self,message):captured.append(message)
  def quit(self):pass
 monkeypatch.setattr(mail.smtplib,'SMTP_SSL',SMTP)
 mail.deliver({'id':store.uid(),'recipient':'owner@example.com','subject':'Your trial','body':'Hi owner','invoice_id':None,'shop_id':owner('willow')['shop_id'],'category':'trial-checkin'},{'from_email':'sales@ivorydigital.uk','security':'ssl','host':'test.invalid','port':465})
 assert captured[0]['Reply-To']=='sales@ivorydigital.uk'
 assert str(captured[0]['From'])=='Ivory Digital <sales@ivorydigital.uk>'

def test_queued_checkin_is_cancelled_on_upgrade_and_is_private_to_admin(service,monkeypatch):
 c,_=service;s=activate(c)
 with store.transaction() as db:
  db.execute('UPDATE boutique_trials SET expires=? WHERE shop_id=?',(store.now()+7*86400,s['id']));trials.tick(db)
 with TestClient(main.app,base_url='https://testserver') as client:
  root='/shop/'+s['slug'];send(client,root,{'email':'trial@example.com','password':P},root)
  messages=client.get(root+'?tab=messages');assert 'How is your boutique app feeling?' not in messages.text
 assert send(c,'/admin/trial',{'shop_id':s['id'],'action':'activate','confirm':'on'},'/admin?tab=trials').status_code==303
 with store.connect() as db:assert db.execute("SELECT status FROM outbox WHERE category='trial-checkin'").fetchone()[0]=='cancelled'
