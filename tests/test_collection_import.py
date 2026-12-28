import io,json,time,socket
from pathlib import Path
import pytest
from PIL import Image
from fastapi.testclient import TestClient
from test_service import service,send,csrf,owner,set_password,login,P
from app import main,store,collection_import as imp

URL='https://boutique.example/'
PRODUCT={'@context':'https://schema.org','@type':'Product','name':'Elodie','brand':{'@type':'Brand','name':'Rose Designer'},'image':'/photos/elodie.png','url':'/dresses/elodie','description':'<p>A lovely gown &amp; lace.</p>','offers':{'priceCurrency':'GBP','price':'1499.50'}}
def html(product=PRODUCT):return '<html><script type="application/ld+json">'+json.dumps(product)+'</script><h1>Elodie</h1></html>'
def scan_fixture(monkeypatch,extra=''):
 def fetch(url,deadline,limit=0,site=None):
  if url.endswith('/robots.txt'):return url,b'User-agent: *\nAllow: /','text/plain'
  return url,(html()+extra).encode(),'text/html'
 monkeypatch.setattr(imp,'fetch',fetch)
def cached(c,shop):
 with store.connect() as db:return imp.preview(db,shop['shop_id'])
def start(c,root='/admin/shops/willow'):
 return send(c,root+'/collection-import/scan',{'website':URL,'permission':'on','setup':'1'},root+'/collection-import?setup=1')
def payload(preview):
 item=preview['items'][0];key=item['id']
 return {'preview':preview['id'],'selected':key,'designers':'Rose Designer','name_'+key:item['name'],'designer_'+key:item['designer'],'description_'+key:item['description'],'price_'+key:item['price'],'photo_'+key:'on','permission':'on','setup':'1'}

def test_product_details_and_designer_links_are_parsed_without_inventing_prices():
 _,items,designers=imp.extract(html()+'<a href="/designers/rosa">Rosa &amp; Co</a>',URL)
 assert items[0]['name']=='Elodie' and items[0]['designer']=='Rose Designer'
 assert items[0]['image']==URL+'photos/elodie.png' and items[0]['price']=='1499.50'
 assert items[0]['description']=='A lovely gown & lace.'
 assert designers==['Rose Designer','Rosa & Co']
 product={**PRODUCT,'offers':{'priceCurrency':'USD','price':'1999'}}
 assert imp.extract(html(product),URL)[1][0]['price']==''
 fallback='<h1>Elodie 2026</h1><meta property="og:image" content="/elodie.jpg">'
 assert imp.extract(fallback,URL+'dresses/elodie')[1][0]['confidence']=='Check name and designer'
 assert not imp.extract(fallback,URL+'designers/rosa')[1]
 assert not imp.extract('<meta property="og:type" content="website"><h1>Our dresses</h1>',URL)[1]

@pytest.mark.parametrize('url',['file:///etc/passwd','http://127.0.0.1/','http://[::1]/','http://169.254.169.254/','http://localhost/','http://router.local/','https://user:pass@example.com/','https://example.com:8443/','https://example.com/\r\nX-Test:yes'])
def test_private_or_non_web_inputs_are_rejected(url):
 with pytest.raises(ValueError):imp.website(url)

def test_dns_private_addresses_and_redirects_are_blocked(monkeypatch):
 def dns(*args,**kwargs):return [(socket.AF_INET,socket.SOCK_STREAM,6,'',('10.0.0.1',443))]
 monkeypatch.setattr(imp.socket,'getaddrinfo',dns)
 with pytest.raises(ValueError,match='public'):imp.fetch(URL,time.monotonic()+3)


def test_fetch_pins_verified_address_and_does_not_follow_private_redirect(monkeypatch):
 monkeypatch.setattr(imp.socket,'getaddrinfo',lambda *a,**k:[(socket.AF_INET,socket.SOCK_STREAM,6,'',('93.184.216.34',443))])
 captures=[]
 monkeypatch.setattr(imp.socket,'create_connection',lambda address,timeout:captures.append(address))
 class Response:
  status=302
  def getheader(self,key,default=None):return 'http://127.0.0.1/private' if key=='Location' else default
 class Connection:
  def __init__(self,host,**kwargs):self.host=host
  def request(self,*args,**kwargs):self._create_connection((self.host,443),3)
  def getresponse(self):return Response()
  def close(self):pass
 monkeypatch.setattr(imp.http.client,'HTTPSConnection',Connection)
 with pytest.raises(ValueError):imp.fetch(URL,time.monotonic()+3)
 assert captures==[('93.184.216.34',443)]


def test_robots_and_same_site_crawl_and_batch_limits(monkeypatch):
 calls=[]
 def fetch(url,deadline,limit=0,site=None):
  calls.append(url)
  if url.endswith('/robots.txt'):return url,b'User-agent: *\nDisallow: /dresses/aaa-private','text/plain'
  content=html()+'<a href="https://elsewhere.example/dresses/x">Other site</a><a href="/dresses/aaa-private">Private</a>'
  content+=''.join(f'<a href="/dresses/gown-{i}">Dress</a>' for i in range(30))
  return url,content.encode(),'text/html'
 monkeypatch.setattr(imp,'fetch',fetch)
 result=imp.scan(URL)
 assert len(result['items'])==1 and result['pages']<=10
 assert not any('elsewhere' in url or url.endswith('/aaa-private') for url in calls)
 assert any('automated' in warning for warning in result['warnings'])


def test_owner_preview_review_import_images_scope_and_duplicate_prevention(service,monkeypatch):
 c,path=service;scan_fixture(monkeypatch);shop=owner('willow');root='/admin/shops/willow'
 # A scan is read-only for the dress collection.
 assert start(c).status_code==303
 preview=cached(c,shop);page=c.get(root+'/collection-import?setup=1')
 assert page.status_code==200 and 'Rose Designer' in page.text and 'Add selected designers' in page.text
 assert 'trial-banner' not in page.text and '/collection-import/photo/' in page.text
 with store.connect() as db:assert db.execute('SELECT count(*) FROM dresses').fetchone()[0]==0
 buffer=io.BytesIO();Image.new('RGB',(800,1000),(200,140,170)).save(buffer,'PNG')
 def fetch_photo(url,deadline,limit=0,site=None):return url,buffer.getvalue(),'image/png'
 monkeypatch.setattr(imp,'fetch',fetch_photo)
 assert c.get(root+'/collection-import/photo/'+preview['items'][0]['id']).status_code==200
 response=send(c,root+'/collection-import/save',payload(preview),root+'/collection-import?setup=1')
 assert response.status_code==303 and '/onboarding?step=collection' in response.headers['location']
 with store.connect() as db:
  row=db.execute('SELECT * FROM dresses WHERE shop_id=?',(shop['shop_id'],)).fetchone()
  assert row['name']=='Elodie' and row['price']==149950 and row['designer']=='Rose Designer'
  assert Image.open(path/'uploads'/row['image']).format=='JPEG'
  assert db.execute('SELECT count(*) FROM dresses WHERE shop_id=?',(owner('rose')['shop_id'],)).fetchone()[0]==0
  assert store.settings(db,'collection-designers:'+shop['shop_id'])==['Rose Designer']
 assert send(c,root+'/collection-import/save',payload(preview),root+'/collection-import').status_code==400
 # A fresh scan skips a dress already imported from the same source.
 scan_fixture(monkeypatch);assert start(c).status_code==303
 preview=cached(c,shop)
 assert preview['items']==[] and any('already in your collection' in warning for warning in preview['warnings'])
 with store.connect() as db:assert db.execute('SELECT count(*) FROM dresses').fetchone()[0]==1
 assert 'saved-designers' in c.get(root+'?tab=dresses').text


def test_permission_csrf_expiry_cross_shop_and_staff_access(service,monkeypatch):
 c,_=service;scan_fixture(monkeypatch);root='/admin/shops/willow';assert start(c).status_code==303
 preview=cached(c,owner('willow'));data=payload(preview)
 assert c.post(root+'/collection-import/scan',data={'website':URL,'permission':'on'}).status_code==403
 assert send(c,root+'/collection-import/scan',{'website':URL},root+'/collection-import').status_code==400
 assert send(c,'/admin/shops/rose/collection-import/save',data,'/admin/shops/rose/collection-import').status_code==400
 assert send(c,root+'/collection-import/save',{**data,'permission':''},root+'/collection-import').status_code==400
 assert send(c,root+'/collection-import/save',{**data,'price_'+preview['items'][0]['id']:'NaN'},root+'/collection-import').status_code==400
 with store.transaction() as db:
  preview['created']=store.now()-3601;store.put(db,'collection-preview:'+owner('willow')['shop_id'],preview)
 assert send(c,root+'/collection-import/save',data,root+'/collection-import').status_code==400
 u=owner('willow');set_password(u['id'])
 with TestClient(main.app,base_url='https://testserver') as client:
  login(client,u['email'])
  assert client.get('/shop/willow/collection-import').status_code==200
  assert client.get('/shop/rose/collection-import',follow_redirects=False).status_code==303
 with store.transaction() as db:
  db.execute("INSERT INTO users(id,shop_id,email,name,role,password,created) VALUES(?,?,?,?,'staff',?,?)",(store.uid(),u['shop_id'],'stylist@example.com','Stylist',store.password_hash(P),store.now()))
 with TestClient(main.app,base_url='https://testserver') as client:
  login(client,'stylist@example.com');assert client.get('/shop/willow/collection-import').status_code==403


def test_designer_only_import_and_failed_photo_keeps_dress(service,monkeypatch):
 c,_=service;scan_fixture(monkeypatch);root='/admin/shops/willow';start(c);preview=cached(c,owner('willow'))
 assert send(c,root+'/collection-import/save',{'preview':preview['id'],'designers':'Rose Designer','permission':'on'},root+'/collection-import').status_code==303
 with store.connect() as db:assert db.execute('SELECT count(*) FROM dresses').fetchone()[0]==0
 start(c);preview=cached(c,owner('willow'))
 monkeypatch.setattr(imp,'image_bytes',lambda *a:(_ for _ in ()).throw(ValueError('photo blocked')))
 data=payload(preview);data['price_'+preview['items'][0]['id']]=''
 response=send(c,root+'/collection-import/save',data,root+'/collection-import')
 assert 'Price on request' in c.get('/book/willow').text
 assert response.status_code==303 and 'photos%20could%20not' in response.headers['location']
 with store.connect() as db:assert db.execute('SELECT image FROM dresses').fetchone()[0]==''


def test_import_failure_rolls_back_files_and_database(service,monkeypatch):
 c,path=service;scan_fixture(monkeypatch);root='/admin/shops/willow';start(c);preview=cached(c,owner('willow'))
 monkeypatch.setattr(imp,'image_bytes',lambda *a:b'photo')
 monkeypatch.setattr(imp,'audit',lambda *a:(_ for _ in ()).throw(RuntimeError('simulate transaction failure')))
 with pytest.raises(RuntimeError):send(c,root+'/collection-import/save',payload(preview),root+'/collection-import')
 with store.connect() as db:assert db.execute('SELECT count(*) FROM dresses').fetchone()[0]==0
 assert not list((path/'uploads').glob('*.jpg'))

@pytest.mark.parametrize('address',['127.0.0.1','10.1.2.3','169.254.169.254','224.0.0.1','::1','ff02::1','::ffff:127.0.0.1','64:ff9b::a00:1','2002:7f00:1::'])
def test_special_and_embedded_private_ip_addresses_are_blocked(address):
 assert not imp.public_address(address)

def test_scan_result_expires_and_empty_sites_give_manual_fallback(monkeypatch):
 monkeypatch.setattr(imp,'fetch',lambda url,*a,**kw:(url,b'<html><h1>Welcome</h1></html>','text/html'))
 result=imp.scan(URL)
 assert result['items']==[] and any('No readable dress' in w for w in result['warnings'])


def test_website_is_saved_in_setup_and_prefilled_for_collection(service):
 c,_=service;root='/admin/shops/willow'
 fields={'name':'Willow','email':'willow@example.com','rooms':'2','buffer':'15','website':'boutique.example','open1':'on','from1':'09:00','to1':'17:00','return_setup':'details'}
 assert send(c,root+'/settings',fields,root+'/onboarding?step=details').status_code==303
 page=c.get(root+'/collection-import?setup=1');assert page.status_code==200 and 'value="https://boutique.example/"' in page.text
 assert 'Your website · optional' in c.get(root+'?tab=settings').text
 assert 'https://boutique.example/' not in c.get('/admin/shops/rose/collection-import').text
 assert send(c,root+'/settings',{k:v for k,v in fields.items() if k!='website'},root+'/onboarding?step=workflow').status_code==303
 assert 'value="https://boutique.example/"' in c.get(root+'/collection-import').text

def test_trial_expiry_during_photo_download_prevents_import(service,monkeypatch):
 from test_trials import signup
 c,path=service;scan_fixture(monkeypatch)
 root=signup(c).headers['location'].removesuffix('/onboarding')
 assert start(c,root).status_code==303
 with store.connect() as db:
  shop=db.execute('SELECT * FROM shops WHERE slug=?',(root.split('/')[-1],)).fetchone()
  preview=imp.preview(db,shop['id'])
 def expire(*args):
  with store.transaction() as db:db.execute('UPDATE boutique_trials SET expires=? WHERE shop_id=?',(store.now()-1,shop['id']))
  return b'photo'
 monkeypatch.setattr(imp,'image_bytes',expire)
 response=send(c,root+'/collection-import/save',payload(preview),root+'/collection-import')
 assert response.status_code==403
 with store.connect() as db:assert db.execute('SELECT count(*) FROM dresses').fetchone()[0]==0
 assert not list((path/'uploads').glob('*.jpg'))

def test_semantic_collection_cards_gallery_designers_and_price_ranges():
 source='''<meta name="description" content="Explore wedding dresses from Rose House, Violet Label and Amber Bridal at Our Boutique.">
 <a href="/dress/elodie" class="gown-card"><img src="/elodie.jpg"><span class="card-body"><span class="gown-name">Elodie</span><span class="gown-designer">Rose House</span><span class="gown-line">Soft lace and a flowing skirt</span><span class="price"><span>From</span><span>£1,400 to £2,350</span></span></span></a>
 <a href="/dresses/violet-ada" data-dress-title="Violet Label Ada" data-dress-designer="Violet Label" data-dress-desc="A satin gown" data-dress-price="£1,450"><img src="/ada.jpg"><h2>Violet Label Ada</h2></a>'''
 _,items,designers=imp.extract(source,URL)
 assert len(items)==2 and items[0]['name']=='Elodie' and items[0]['price']==''
 assert items[0]['designer']=='Rose House' and items[0]['description']=='Soft lace and a flowing skirt'
 assert items[1]['name']=='Ada' and items[1]['designer']=='Violet Label' and items[1]['price']=='1450.00'
 assert designers==['Rose House','Violet Label','Amber Bridal']

def test_large_collection_rescan_offers_next_unimported_batch(service,monkeypatch):
 c,_=service;root='/admin/shops/willow';shop=owner('willow')
 product_list=[{**PRODUCT,'name':f'Gown {i}','url':f'/dresses/gown-{i}'} for i in range(30)]
 def fetch(url,*args,**kwargs):
  if url.endswith('/robots.txt'):return url,b'User-agent: *\nAllow: /','text/plain'
  return url,html(product_list).encode(),'text/html'
 monkeypatch.setattr(imp,'fetch',fetch)
 assert start(c).status_code==303
 preview=cached(c,shop);assert len(preview['items'])==24 and 'remaining_items' not in preview
 # Represent the first batch already imported, using the same source identifiers.
 import hashlib
 with store.transaction() as db:
  store.put(db,'collection-sources:'+shop['shop_id'],{hashlib.sha256((item['source']+'\n'+item['name']).encode()).hexdigest():'existing' for item in preview['items']})
 assert start(c).status_code==303
 next_batch=cached(c,shop)
 assert len(next_batch['items'])==6 and next_batch['items'][0]['name']=='Gown 24'


def test_scan_finishing_during_render_does_not_strand_preview(service,monkeypatch):
 c,_=service
 sid=owner('willow')['shop_id']
 with store.transaction() as db:
  store.put(db,'collection-job:'+sid,dict(state='pending',created=store.now(),message='Searching'))
 original=imp.preview
 def finishing(db,shop):
  result=original(db,shop)
  if not result and shop==sid:
   monkeypatch.setattr(imp,'preview',original)
   with store.transaction() as worker:
    store.put(worker,'collection-preview:'+sid,dict(created=store.now(),id='completed',items=[],designers=['Rose'],pages=1,website=URL))
    store.put(worker,'collection-job:'+sid,dict(state='ready',created=store.now()))
  return result
 monkeypatch.setattr(imp,'preview',finishing)
 path='/admin/shops/willow/collection-import?setup=1'
 first=c.get(path).text
 # A pending page will poll. A ready page must already contain its review form.
 assert 'data-state="pending"' in first or 'data-import-save' in first
 assert 'data-import-save' in c.get(path).text
