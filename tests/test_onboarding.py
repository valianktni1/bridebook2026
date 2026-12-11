import io,json,re
from PIL import Image
from fastapi.testclient import TestClient
from test_service import service,owner,set_password,send,login,csrf,P
from app import main,store,branding,onboarding

def test_owner_first_login_resume_and_staff_boundary(service):
 c,_=service;u=owner('willow');set_password(u['id'])
 with TestClient(main.app,base_url='https://testserver') as owner_client:
  response=login(owner_client,u['email']);assert response.headers['location']=='/shop/willow/onboarding'
  for step in onboarding.KEYS:
   page=owner_client.get('/shop/willow/onboarding?step='+step);assert page.status_code==200,(step,page.text[:500])
  assert owner_client.get('/shop/rose/onboarding',follow_redirects=False).status_code==303
  response=send(owner_client,'/shop/willow/onboarding',{'step':'brand','reviewed':'on'},'/shop/willow/onboarding?step=brand');assert response.status_code==303
  response=send(owner_client,'/shop/willow/onboarding',{'step':'details','action':'later'},'/shop/willow/onboarding?step=details');assert response.status_code==303
  with store.connect() as db:
   state=onboarding.progress(db,{'id':u['shop_id']});assert state['done']==['brand'];assert state['deferred'];assert onboarding.destination(db,u)=='/shop/willow'
 with store.transaction() as db:
  staff=store.uid();db.execute("INSERT INTO users(id,shop_id,email,name,role,password,created) VALUES(?,?,?,?,'staff',?,?)",(staff,u['shop_id'],'stylist@example.com','Stylist',store.password_hash(P),store.now()))
 with TestClient(main.app,base_url='https://testserver') as stylist:
  login(stylist,'stylist@example.com');assert stylist.get('/shop/willow/onboarding').status_code==403
  assert send(stylist,'/shop/willow/brand',{'colour':'#a62d66'},'/shop/willow').status_code==403

def test_setup_completion_validation_and_scope(service):
 c,_=service;u=owner('willow');url='/admin/shops/willow/onboarding'
 assert send(c,url,{'step':'tour','reviewed':'on'},url).status_code==400
 assert send(c,url,{'step':'brand'},url).status_code==400
 for step in onboarding.KEYS:
  assert send(c,url,{'step':step,'reviewed':'on'},url+'?step='+step).status_code==303
 with store.connect() as db:
  assert onboarding.progress(db,{'id':u['shop_id']})['complete']
  assert onboarding.destination(db,u)=='/shop/willow'
  assert onboarding.progress(db,{'id':owner('rose')['shop_id']})['count']==0
 with store.transaction() as db:db.execute('UPDATE types SET active=0 WHERE shop_id=?',(u['shop_id'],))
 assert send(c,url,{'step':'visits','reviewed':'on'},url).status_code==400
 assert c.get(url+'?step=../../admin').status_code==400

def test_brand_logo_validation_persistence_and_public_scope(service):
 c,path=service;url='/admin/shops/willow/brand';page='/admin/shops/willow/onboarding?step=brand'
 image=Image.new('RGBA',(400,160),(166,45,102,200));buffer=io.BytesIO();image.save(buffer,'PNG')
 response=c.post(url,data={'csrf':csrf(c.get(page)),'colour':'#a62d66','return_setup':'brand'},files={'logo':('logo.png',buffer.getvalue(),'image/png')},follow_redirects=False)
 assert response.status_code==303 and '/onboarding?step=brand' in response.headers['location']
 with store.connect() as db:
  s=db.execute("SELECT * FROM shops WHERE slug='willow'").fetchone();brand=branding.identity(db,s['id']);assert brand['colour']=='#a62d66';assert re.fullmatch('[a-f0-9]{32}\\.png',brand['logo'])
 saved=path/'uploads'/brand['logo'];assert saved.exists();assert Image.open(saved).format=='PNG'
 logo=c.get('/brand/willow/logo');assert logo.status_code==200 and logo.headers['content-type']=='image/png';assert c.get('/brand/rose/logo').status_code==404
 public=c.get('/book/willow');assert 'data-branded' in public.text and '/brand/willow/logo' in public.text and '--brand:#a62d66' in public.text
 assert '--brand:#a62d66' not in c.get('/book/rose').text
 assert '--brand:#a62d66' not in c.get('/admin').text
 assert send(c,url,{'colour':'red; background:url(https://example.com)'},page).status_code==400
 bad=c.post(url,data={'csrf':csrf(c.get(page)),'colour':'#000000'},files={'logo':('bad.svg',b'<svg onload="alert(1)"/>','image/svg+xml')});assert bad.status_code==400
 assert len(list((path/'uploads').glob('*.png')))==1
 assert send(c,url,{'colour':'#456b59','remove_logo':'on'},page).status_code==303
 assert c.get('/brand/willow/logo').status_code==404
 assert '--brand:#456b59' in c.get('/book/willow').text

def test_generated_palette_readability_and_return_to_setup(service):
 for colour in ['#ffffff','#ffff00','#000000','#a62d66','#00ff00','#0000ff','#f9cddd']:
  p=branding.palette(colour)
  assert branding.contrast(p['plum'],'#ffffff')>=4.5
  for surface in ['paper','rose','gold','lilac','sage']:
   assert branding.contrast(p['ink'],p[surface])>=4.5
   assert branding.contrast(p['muted'],p[surface])>=4.5
  assert '--tone-' in branding.css_tokens(colour)
 c,_=service;u=owner('willow')
 with store.connect() as db:t=db.execute('SELECT * FROM types WHERE shop_id=? LIMIT 1',(u['shop_id'],)).fetchone()
 result=send(c,'/admin/shops/willow/type',{'id':t['id'],'name':'First visit','duration':120,'guests':3,'active':'on','return_setup':'visits'},'/admin/shops/willow/onboarding?step=visits')
 assert result.status_code==303 and '/onboarding?step=visits' in result.headers['location']

def test_brand_logo_is_part_of_verified_recovery(service):
 from app import backups
 c,path=service;u=owner('willow');filename='a'*32+'.png'
 (path/'uploads'/filename).write_bytes(b'logo backup content')
 with store.transaction() as db:store.put(db,'brand:'+u['shop_id'],{'logo':filename,'colour':'#a62d66'})
 assert backups.inspect_restored(path)['status']=='verified'
 (path/'uploads'/filename).unlink()
 import pytest
 with pytest.raises(ValueError,match='missing a boutique logo'):backups.inspect_restored(path)

def test_rendered_signup_logo_form_saves_and_advances_without_losing_progress(service):
 from html.parser import HTMLParser
 from test_trials import signup
 class BrandForm(HTMLParser):
  def __init__(self):super().__init__();self.inside=False;self.values={};self.action=None
  def handle_starttag(self,tag,attrs):
   attrs=dict(attrs)
   if tag=='form' and 'data-brand-form' in attrs:self.inside=True;self.action=attrs['action']
   if self.inside and tag=='input' and attrs.get('name') and attrs.get('type') not in ('file','checkbox'):
    self.values[attrs['name']]=attrs.get('value','')
  def handle_endtag(self,tag):
   if tag=='form':self.inside=False
 c,path=service
 result=signup(c);root=result.headers['location'].removesuffix('/onboarding')
 page=c.get(result.headers['location']);assert 'trial-banner' not in page.text
 form=BrandForm();form.feed(page.text);assert form.values['continue_setup']=='brand'
 image=io.BytesIO();Image.new('RGBA',(180,80),(166,45,102,255)).save(image,'PNG')
 response=c.post(form.action,data={**form.values,'colour':'#a62d66'},files={'logo':('logo.png',image.getvalue(),'image/png')},follow_redirects=False)
 assert response.status_code==303 and root+'/onboarding?step=details' in response.headers['location']
 next_page=c.get(response.headers['location']);assert '1 of 8 steps reviewed' in next_page.text and 'trial-banner' not in next_page.text
 with store.connect() as db:
  shop=db.execute('SELECT * FROM shops WHERE slug=?',(root.split('/')[-1],)).fetchone()
  assert onboarding.progress(db,shop)['done']==['brand']
  brand=branding.identity(db,shop['id']);assert brand['colour']=='#a62d66' and (path/'uploads'/brand['logo']).exists()
 assert c.get('/brand/'+shop['slug']+'/logo').status_code==200
 # Ordinary settings saves keep their existing behavior and do not advance setup.
 assert send(c,root+'/brand',{'colour':'#456b59'},root+'?tab=settings').headers['location'].startswith(root+'?tab=settings')
 for step in onboarding.KEYS[1:]:
  result=send(c,root+'/onboarding',{'step':step,'reviewed':'on'},root+'/onboarding?step='+step)
  assert result.status_code==303
 assert 'trial-banner' in c.get(root).text
 assert 'trial-banner' not in c.get(root+'/onboarding').text
 c.post(root+'/logout',data={'csrf':csrf(c.get(root))})
 assert 'trial-banner' not in c.get(root).text
