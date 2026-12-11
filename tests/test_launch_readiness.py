import re,json
from fastapi.testclient import TestClient
from test_service import service,send,csrf,login,P,owner,set_password
from app import main,store,readiness
ROOT='/admin/shops/willow'

def configure_mail():
 with store.transaction() as c:store.put(c,'smtp',{'enabled':True,'host':'smtp.test.invalid','from_email':'test@example.com'})
def get_shop():
 with store.connect() as c:return dict(c.execute("SELECT * FROM shops WHERE slug='willow'").fetchone())
def report():
 with store.connect() as c:return readiness.summary(c,get_shop())
def token():
 with store.connect() as c:
  row=c.execute("SELECT * FROM outbox WHERE category='launch-check' ORDER BY rowid DESC").fetchone()
 return row,re.search(r'/email-check\?token=([^\s]+)',row['body']).group(1)

def test_readiness_does_not_claim_email_delivery_before_recipient_confirmation(service):
 c,_=service;configure_mail();set_password(owner('willow')['id'])
 initial=report();assert initial['count']<initial['total'] and not initial['ready']
 assert send(c,ROOT+'/readiness/email',{},ROOT+'/readiness').status_code==303
 row,raw=token()
 assert report()['email_status']=='queued' and not report()['email_confirmed']
 # Provider acceptance is not inbox confirmation, and link-scanner GETs do not confirm.
 with store.transaction() as db:db.execute("UPDATE outbox SET status='sent' WHERE id=?",(row['id'],))
 with TestClient(main.app,base_url='https://testserver') as recipient:
  page=recipient.get('/email-check?token='+raw);assert page.status_code==200
  assert not report()['email_confirmed']
  response=send(recipient,'/email-check',{'receipt_token':raw},'/email-check?token='+raw)
  assert response.status_code==200 and 'Email confirmed' in response.text
  assert recipient.post('/email-check',data={'csrf':csrf(page),'receipt_token':raw}).status_code==400
 assert report()['email_confirmed']
 assert send(c,ROOT+'/readiness/review',{'reviewed':'on'},ROOT+'/readiness').status_code==303
 assert report()['ready']
 # Settings/contact changes require fresh checks.
 with store.transaction() as db:db.execute("UPDATE shops SET email='new@example.com' WHERE slug='willow'")
 assert not report()['email_confirmed'] and not next(v for v in report()['checks'] if v['key']=='form')['ok']

def test_smtp_changes_expiry_and_superseded_links_cannot_confirm(service):
 c,_=service;configure_mail();send(c,ROOT+'/readiness/email',{},ROOT+'/readiness');_,first=token()
 send(c,ROOT+'/readiness/email',{},ROOT+'/readiness');row,second=token()
 assert first!=second
 assert c.get('/email-check?token='+first).status_code==400
 # No confirmation is accepted before the worker records provider acceptance.
 assert send(c,'/email-check',{'receipt_token':second},'/email-check?token='+second).status_code==400
 with store.transaction() as db:
  proof=store.settings(db,'email-receipt:'+get_shop()['id']);proof['created']=store.now()-86401
  store.put(db,'email-receipt:'+get_shop()['id'],proof)
 assert c.get('/email-check?token='+second).status_code==400
 send(c,ROOT+'/readiness/email',{},ROOT+'/readiness');_,third=token()
 with store.transaction() as db:store.put(db,'smtp',{'enabled':True,'host':'different.test.invalid','from_email':'test@example.com'})
 assert c.get('/email-check?token='+third).status_code==400
 assert send(c,ROOT+'/readiness/email',{},ROOT+'/readiness').status_code==429

def test_shop_setup_readiness_csrf_scope_and_email_token_privacy(service):
 c,_=service;configure_mail();u=owner('willow');set_password(u['id'])
 with TestClient(main.app,base_url='https://testserver') as client:
  login(client,u['email'])
  assert client.get('/shop/willow/readiness').status_code==200
  assert client.get('/shop/rose/readiness',follow_redirects=False).status_code==303
  assert client.post('/shop/willow/readiness/email').status_code==403
  assert send(client,'/shop/willow/readiness/email',{},'/shop/willow/readiness').status_code==303
  row,raw=token()
  page=client.get('/shop/willow?tab=messages');assert raw not in page.text and row['subject'] not in page.text
 assert not report()['ready']
 with store.transaction() as db:
  hours=json.loads(get_shop()['hours'])
  for h in hours:h['open']=False
  db.execute('UPDATE shops SET hours=? WHERE slug=?',(json.dumps(hours),'willow'))
 assert not next(v for v in report()['checks'] if v['key']=='team')['ok']
 assert not next(v for v in report()['checks'] if v['key']=='hours')['ok']

def test_admin_reset_change_and_recovery_stay_in_admin_portal(service):
 c,_=service
 with TestClient(main.app,base_url='https://testserver') as client:
  page=client.get('/admin/forgot');assert page.status_code==200 and 'action="/admin/forgot"' in page.text
  assert 'name="shop"' not in page.text
  response=send(client,'/admin/forgot',{'email':store.ADMIN},'/admin/forgot');assert response.status_code==200
  with store.connect() as db:
   body=db.execute("SELECT body FROM outbox WHERE recipient=? ORDER BY rowid DESC LIMIT 1",(store.ADMIN,)).fetchone()[0]
  raw=re.search(r'/activate\?token=([^\s]+)',body).group(1)
  result=send(client,'/activate',{'token':raw,'password':P,'confirm':P},'/activate?token='+raw)
  assert result.status_code==303 and result.headers['location']=='/admin?created=1'
  assert send(client,'/admin',{'email':store.ADMIN,'password':P},'/admin').headers['location']=='/admin'
  result=send(client,'/account',{'current_password':P,'password':P,'confirm':P},'/account')
  assert result.status_code==303 and result.headers['location']=='/admin'
  assert 'Administrator sign-in.' in client.get('/admin').text

def test_setup_field_errors_are_specific_and_transactional(service):
 c,_=service
 page=c.get(ROOT+'/onboarding?step=details')
 data={'csrf':csrf(page),'name':'Unsaved boutique','email':'valid@example.com','rooms':'999','buffer':'15','return_setup':'details'}
 result=c.post(ROOT+'/settings',data=data,headers={'Accept':'application/json'})
 assert result.status_code==400 and result.json()['field']=='rooms'
 assert get_shop()['name']!='Unsaved boutique'
 result=c.post(ROOT+'/brand',data={'csrf':csrf(page),'colour':'notacolour','return_setup':'brand'},headers={'Accept':'application/json'})
 assert result.status_code==400 and result.json()['field']=='colour'


def test_local_logo_preview_is_allowed_without_relaxing_script_policy(service):
 c,_=service
 page=c.get(ROOT+'/onboarding?step=brand')
 policy=page.headers['content-security-policy']
 assert "img-src 'self' data: blob:" in policy
 assert "script-src 'self'" in policy and "script-src 'self' 'unsafe-inline'" not in policy
 assert page.headers['x-frame-options']=='DENY'
