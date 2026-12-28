"""Owner-reviewed collection imports from a boutique's public website."""
import hashlib,http.client,io,ipaddress,json,re,socket,ssl,threading,time,warnings
from decimal import Decimal,InvalidOperation
from html import unescape
from html.parser import HTMLParser
from urllib.parse import urljoin,urlsplit,urlunsplit,quote
from urllib.robotparser import RobotFileParser
from PIL import Image,ImageOps
from fastapi import APIRouter,Request,HTTPException
from starlette.concurrency import run_in_threadpool
from starlette.background import BackgroundTask
from . import main as core
from .store import connect,transaction,settings,put,uid,now,audit,limited
from .booking import text
router=APIRouter()
AGENT='IvoryBoutiqueImporter/1.0'
MAX_ITEMS=24
SCAN_SLOTS=threading.BoundedSemaphore(3)

def public_address(value):
 ip=ipaddress.ip_address(value)
 if not ip.is_global or ip.is_multicast or ip.is_reserved:return False
 if isinstance(ip,ipaddress.IPv6Address):
  if ip.ipv4_mapped or ip.sixtofour or ip.teredo:return False
  if ip in ipaddress.ip_network('64:ff9b::/96') or ip in ipaddress.ip_network('64:ff9b:1::/48'):return False
 return True

def clean(value,limit=200):
 return text(unescape(re.sub('<[^>]*>',' ',str(value or ''))),limit).strip()

def website(value):
 value=str(value or '').strip()
 if len(value)>2000:raise ValueError('Use a website address shorter than 2,000 characters.')
 if value and '://' not in value:value='https://'+value
 try:
  u=urlsplit(value);host=(u.hostname or '').encode('idna').decode('ascii')
  if u.scheme not in ('http','https') or not host or u.username or u.password or u.port not in (None,80 if u.scheme=='http' else 443):raise ValueError()
  if any(ord(ch)<33 or ord(ch)==127 for ch in value) or '\\' in value:raise ValueError()
  if host=='localhost' or host.endswith(('.localhost','.local','.internal')):raise ValueError()
  try:
   if not public_address(host):raise ValueError('Private website addresses are not supported.')
  except ValueError as exc:
   if 'Private' in str(exc):raise
  netloc='['+host+']' if ':' in host else host
  return urlunsplit((u.scheme,netloc,quote(u.path or '/',safe='/%:@!$&\'()*+,;=-._~'),quote(u.query,safe='/%?:@!$&\'()*+,;=-._~'),''))
 except (ValueError,UnicodeError):raise ValueError('Enter a public website address, such as https://yourboutique.co.uk.')

def same_site(a,b):return urlsplit(a).hostname.removeprefix('www.')==urlsplit(b).hostname.removeprefix('www.')

def fetch(url,deadline,limit=2*1024*1024,site=None):
 """Resolve public IPs, pin the connection, verify TLS, and recheck redirects."""
 for _ in range(4):
  url=website(url);u=urlsplit(url)
  if site and not same_site(url,site):raise ValueError('The website redirected to another domain. Enter its final boutique address.')
  remaining=deadline-time.monotonic()
  if remaining<=0:raise ValueError('The website took too long to respond. Try its collection page directly.')
  addresses=socket.getaddrinfo(u.hostname,443 if u.scheme=='https' else 80,type=socket.SOCK_STREAM)
  if not addresses or any(not public_address(a[4][0]) for a in addresses):raise ValueError('Only public websites can be imported.')
  address=addresses[0][4][0];timeout=min(5,remaining)
  conn=http.client.HTTPSConnection(u.hostname,timeout=timeout,context=ssl.create_default_context()) if u.scheme=='https' else http.client.HTTPConnection(u.hostname,timeout=timeout)
  # The validated IP is reused for this connection; there is no second DNS lookup.
  conn._create_connection=lambda _target,timeout,*args,**kwargs:socket.create_connection((address,443 if u.scheme=='https' else 80),timeout)
  try:
   conn.request('GET',urlunsplit(('','',u.path or '/',u.query,'')),headers={'User-Agent':AGENT,'Accept-Encoding':'identity','Accept':'text/html,application/json,image/*;q=0.8'})
   response=conn.getresponse()
   if response.status in (301,302,303,307,308):
    url=urljoin(url,response.getheader('Location',''));continue
   if response.status==404:return url,b'', 'missing'
   if response.status!=200:raise ValueError('This website does not allow the importer to read that page. You can still add dresses manually.')
   if response.getheader('Content-Encoding','identity') not in ('','identity'):raise ValueError('The website sent an unsupported response. Try a collection page directly.')
   length=response.getheader('Content-Length')
   if length and int(length)>limit:raise ValueError('That page or photo is too large to import.')
   chunks=[];size=0
   while True:
    remaining=deadline-time.monotonic()
    if remaining<=0:raise ValueError('The website took too long to respond.')
    conn.sock and conn.sock.settimeout(min(5,remaining))
    chunk=response.read(min(65536,limit+1-size))
    if not chunk:break
    chunks.append(chunk);size+=len(chunk)
    if size>limit:raise ValueError('That page or photo is too large to import.')
   return url,b''.join(chunks),(response.getheader('Content-Type','').split(';')[0]).lower()
  finally:conn.close()
 raise ValueError('The website redirected too many times.')

class Page(HTMLParser):
 def __init__(self):
  super().__init__(convert_charrefs=True);self.links=[];self.meta={};self.scripts=[];self.script=None;self.anchor=None;self.heading=None;self.headings=[];self.title='';self.in_title=False;self.stack=[];self.captures=[]
 def handle_starttag(self,tag,attrs):
  a=dict(attrs)
  if tag not in ('area','base','br','col','embed','hr','img','input','link','meta','param','source','track','wbr'):self.stack.append(tag)
  if tag=='script':self.script=[] if a.get('type','').lower()=='application/ld+json' else None
  if tag=='a':
   self.anchor={'href':a.get('href',''),'text':''}
   for field,attributes in {'name':('data-dress-title','data-product-title'),'designer':('data-dress-designer','data-product-vendor'),'description':('data-dress-desc','data-product-description'),'price_text':('data-dress-price','data-product-price')}.items():
    value=next((a[key] for key in attributes if a.get(key)),None)
    if value:self.anchor[field]=clean(value,2000)
  if tag=='meta':self.meta[a.get('property',a.get('name','')).lower()]=a.get('content','')
  if tag=='h1':self.heading=[]
  if tag=='title':self.in_title=True
  if tag=='img' and self.anchor is not None:
   if not self.anchor.get('image'):self.anchor['image']=a.get('data-src') or a.get('data-lazy-src') or a.get('src','')
   if not self.anchor['text']:self.anchor['text']=a.get('alt','')
  if self.anchor is not None and tag not in ('a','img'):
   classes=a.get('class','').lower();field=None
   if re.search(r'(?:gown|dress|product)[-_](?:name|title)',classes) or tag in ('h2','h3'):field='name'
   if re.search(r'(?:designer|brand)',classes):field='designer'
   if re.search(r'(?:gown-line|description)',classes):field='description'
   if re.search(r'(?:^|[\s_-])price(?:$|[\s_-])',classes):field='price_text'
   if field:self.captures.append({'depth':len(self.stack),'field':field,'text':[],'row':self.anchor})
 def handle_data(self,data):
  for capture in self.captures:capture['text'].append(data)
  if self.script is not None:self.script.append(data)
  if self.anchor is not None:self.anchor['text']+=' '+data
  if self.heading is not None:self.heading.append(data)
  if self.in_title:self.title+=data
 def handle_endtag(self,tag):
  if tag in self.stack:
   last=len(self.stack)-1-self.stack[::-1].index(tag);self.stack=self.stack[:last]
   completed=[c for c in self.captures if c['depth']>len(self.stack)]
   for capture in completed:capture['row'][capture['field']]=clean(' '.join(capture['text']),2000)
   self.captures=[c for c in self.captures if c not in completed]
  if tag=='script' and self.script is not None:
   try:self.scripts.append(json.loads(''.join(self.script)))
   except (ValueError,RecursionError):pass
   self.script=None
  if tag=='a' and self.anchor is not None:self.links.append(self.anchor);self.anchor=None
  if tag=='h1' and self.heading is not None:self.headings.append(clean(' '.join(self.heading)));self.heading=None
  if tag=='title':self.in_title=False

def nodes(value,depth=0):
 if depth>20:return
 if isinstance(value,dict):
  yield value
  for v in value.values():yield from nodes(v,depth+1)
 elif isinstance(value,list):
  for v in value:yield from nodes(v,depth+1)

def types(node):
 value=node.get('@type',[]);return [str(t).rsplit('/',1)[-1] for t in (value if isinstance(value,list) else [value])]

def first_url(value,base):
 if isinstance(value,list):value=value[0] if value else ''
 if isinstance(value,dict):value=value.get('contentUrl') or value.get('url') or value.get('@id','')
 if not isinstance(value,str) or not value:return ''
 try:return website(urljoin(base,unescape(value)))
 except ValueError:return ''

def price_of(offers):
 if isinstance(offers,list):offers=offers[0] if offers else {}
 if not isinstance(offers,dict) or offers.get('priceCurrency')!='GBP':return ''
 try:
  value=Decimal(str(offers.get('price','')))
  return str(value.quantize(Decimal('.01'))) if value.is_finite() and 0<=value<=1000000 else ''
 except InvalidOperation:return ''

def extract(html,url):
 page=Page();page.feed(html);items=[];designers=[]
 for script in page.scripts:
  for n in nodes(script):
   if 'Product' not in types(n):continue
   name=clean(n.get('name'));brand=n.get('brand',{})
   if isinstance(brand,list):brand=brand[0] if brand else {}
   designer=clean(brand.get('name','') if isinstance(brand,dict) else brand)
   if not name:continue
   if designer:designers.append(designer)
   items.append({'name':name,'designer':designer,'description':clean(n.get('description'),2000),'image':first_url(n.get('image'),url),'source':first_url(n.get('url'),url) or url,'price':price_of(n.get('offers')),'confidence':'Website product details'})
 # Open Graph fallback is limited to explicit product pages, not generic galleries.
 detail_path=re.search(r'/(?:products?|(?:wedding-|bridal-)?dress(?:es)?|gowns?)/[^/]+',urlsplit(url).path,re.I)
 heading=page.headings[0] if page.headings else ''
 possible_detail=bool(detail_path and heading and page.meta.get('og:image') and not re.search(r'collection|our dresses|wedding dresses|all dresses',heading,re.I))
 if not items and (page.meta.get('og:type','').startswith('product') or possible_detail):
  name=clean(page.meta.get('og:title') or (page.headings[0] if page.headings else ''))
  if name:items.append({'name':name,'designer':clean(page.meta.get('product:brand')),'description':clean(page.meta.get('og:description'),2000),'image':first_url(page.meta.get('og:image'),url),'source':url,'price':price_of({'priceCurrency':page.meta.get('product:price:currency'),'price':page.meta.get('product:price:amount')}),'confidence':'Check name and designer'})
 for link in page.links:
  path=urlsplit(urljoin(url,link['href'])).path.lower();label=clean(link['text'],100)
  if re.search(r'/(?:designers?|brands?)/[^/]+',path) and label and not re.fullmatch(r'(?:our )?(?:designers?|brands?)|read more|view.*|discover.*|learn more',label,re.I):designers.append(re.sub(r'^About\s+|[→↗]','',label,flags=re.I).strip())
  # Semantic product-card fields work even when a collection has no Product schema.
  if link.get('name') and re.search(r'/(?:products?|dress(?:es)?|gowns?)/[^/]+',path):
   amount=re.fullmatch(r'\s*£\s*([\d,]+(?:\.\d{1,2})?)\s*',link.get('price_text',''))
   price=price_of({'priceCurrency':'GBP','price':amount[1].replace(',','')}) if amount else ''
   designer=clean(link.get('designer'))
   name=clean(link['name'])
   if designer and name.casefold().startswith(designer.casefold()+' '):name=name[len(designer):].strip()
   items.append({'name':name,'designer':designer,'description':clean(link.get('description'),2000),'image':first_url(link.get('image'),url),'source':first_url(link['href'],url),'price':price,'confidence':'Website collection card · check details'})
   if designer:designers.append(designer)
 # Some boutique designer galleries name their labels in the page description.
 description=page.meta.get('description') or page.meta.get('og:description','')
 match=re.search(r'(?:dresses|gowns)\s+(?:from|by)\s+(.+?)(?:\s+at\s|\.\s|$)',description,re.I)
 if match:
  for label in re.split(r',|\s+and\s+',match[1]):
   label=clean(label.strip(' .'),100)
   if 1<len(label)<70 and len(label.split())<=7:designers.append(label)
 unique={}
 for item in items:
  key=(item['source'],item['name'].casefold())
  if key not in unique:unique[key]=item
 return page,list(unique.values()),list(dict.fromkeys(designers))

def scan(value):
 start=website(value);deadline=time.monotonic()+25;warnings_=[];items=[];designers=[];seen=set();pending=[start];robots={}
 while pending and len(seen)<10 and len(items)<MAX_ITEMS and time.monotonic()<deadline:
  url=pending.pop(0)
  if url in seen:continue
  seen.add(url)
  try:
   origin=urlunsplit((*urlsplit(url)[:2],'','',''))
   if origin not in robots:
    _,raw,kind=fetch(origin+'/robots.txt',deadline,limit=256*1024,site=start)
    rp=RobotFileParser();rp.parse(raw.decode('utf-8','replace').splitlines() if kind!='missing' else []);robots[origin]=rp
   if not robots[origin].can_fetch(AGENT,url):
    warnings_.append('The website asks automated readers to skip some pages.');continue
   final,raw,kind=fetch(url,deadline,site=start)
   if kind not in ('text/html','application/xhtml+xml'):continue
   page,found,brands=extract(raw.decode('utf-8','replace'),final);items.extend(found);designers.extend(brands)
   candidates=[]
   for link in page.links:
    target=first_url(link['href'],final)
    if not target or not same_site(target,start) or target in seen:continue
    path=urlsplit(target).path.lower()
    if any(x in path for x in ('/cart','/checkout','/account','/login','/contact','/privacy','/blog','/news')):continue
    if re.search(r'(dress|gown|bridal|designer|collection|/products?/)',path):
     priority=0 if re.search(r'/products?/|/(?:wedding-)?(?:dress(?:es)?|gowns?)/[^/]+',path) else 1
     candidates.append((priority,target))
   pending=list(dict.fromkeys([*(v for _,v in sorted(candidates)),*pending]))[:80]
  except (ValueError,OSError,http.client.HTTPException,RecursionError):
   warnings_.append('Some pages could not be read. You can scan a specific designer or dress page instead.')
 unique={}
 for item in items:
  key=(item['source'],item['name'].casefold())
  if key not in unique:item['id']=uid();unique[key]=item
 all_items=list(unique.values())[:300];result=all_items[:MAX_ITEMS]
 if not result:warnings_.append('No readable dress details were found. Try a collection or individual dress page. Websites that load their collection only after opening in a browser may need manual entry.')
 elif pending or len(items)>MAX_ITEMS:warnings_.append('This preview is a limited batch. Import these, then scan a specific collection page for more.')
 return {'id':uid(),'created':now(),'website':start,'items':result,'remaining_items':all_items[MAX_ITEMS:],'designers':list(dict.fromkeys(designers))[:60],'warnings':list(dict.fromkeys(warnings_)),'pages':len(seen)}

def image_bytes(url,deadline):
 _,raw,kind=fetch(url,deadline,limit=5*1024*1024)
 if kind not in ('image/jpeg','image/png','image/webp'):raise ValueError('Unsupported image')
 with warnings.catch_warnings():
  warnings.simplefilter('error',Image.DecompressionBombWarning)
  with Image.open(io.BytesIO(raw)) as opened:
   if opened.format not in ('JPEG','PNG','WEBP') or opened.width*opened.height>20000000:raise ValueError('Unsupported image')
   image=ImageOps.exif_transpose(opened).convert('RGB');image.thumbnail((1200,1200));out=io.BytesIO();image.save(out,format='JPEG',quality=82);return out.getvalue()

def scope(request):
 core.owner_only(request)
 with connect() as c:return dict(core.shop_for(request,c))

def preview(c,sid):
 value=settings(c,'collection-preview:'+sid,{})
 return value if value and now()-value.get('created',0)<3600 else {}

def job_status(c,sid):
 job=settings(c,'collection-job:'+sid,{})
 if job.get('state')=='pending' and now()-job.get('created',0)>90:
  return {**job,'state':'failed','message':'The website search was interrupted or took too long. You can try again from your collection.'}
 if job.get('state')=='ready':
  result=preview(c,sid)
  if result:
   return {**job,'dresses':len(result['items']),'designers':len(result['designers']),'message':f"Your website preview is ready: {len(result['items'])} possible dresses and {len(result['designers'])} designer names. Check what you would like to add."}
  return {**job,'state':'idle','message':'You can search another collection page whenever you need.'}
 return job

def invalidate(c,sid):
 put(c,'collection-job:'+sid,{'id':uid(),'state':'idle','created':now()})
 put(c,'collection-preview:'+sid,{})

def run_job(sid,actor_id,url,token):
 acquired=SCAN_SLOTS.acquire(blocking=False)
 result=None
 message='The importer is busy. Please try again in a moment.'
 try:
  with connect() as c:
   job=settings(c,'collection-job:'+sid,{})
   actor=c.execute('SELECT * FROM users WHERE id=? AND active=1',(actor_id,)).fetchone()
   if job.get('id')!=token or not actor or actor['role'] not in ('owner','admin') or actor['role']=='owner' and actor['shop_id']!=sid:return
  if acquired:
   try:result=scan(url)
   except Exception:message='We could not finish reading your website. Carry on with setup; you can try a collection page or add dresses manually.'
 finally:
  if acquired:SCAN_SLOTS.release()
 with transaction() as c:
  current=settings(c,'collection-job:'+sid,{})
  # A newer website, another scan or a cleared website supersedes this job.
  if current.get('id')!=token or settings(c,'collection-site:'+sid,'')!=url:return
  actor=c.execute('SELECT * FROM users WHERE id=? AND active=1',(actor_id,)).fetchone()
  shop=c.execute('SELECT * FROM shops WHERE id=?',(sid,)).fetchone()
  if not actor or not shop or actor['role'] not in ('owner','admin') or actor['role']=='owner' and (actor['shop_id']!=sid or not shop['active']):
   put(c,'collection-job:'+sid,{**current,'state':'failed','message':'The website search stopped because account access changed.'});return
  if result is not None:
   # Repeated collection scans offer the next unimported batch.
   candidates=[*result['items'],*result.pop('remaining_items',[])]
   imported=settings(c,'collection-sources:'+sid,{})
   fresh=[item for item in candidates if hashlib.sha256((item['source']+'\n'+item['name']).encode()).hexdigest() not in imported]
   result['items']=fresh[:MAX_ITEMS]
   if candidates and not fresh:result['warnings'].append('The dresses found on this page are already in your collection. Try another collection or dress page.')
   if len(fresh)>MAX_ITEMS:result['warnings'].append('After importing this batch, search the same collection page again to find the next dresses.')
   put(c,'collection-preview:'+sid,result)
   put(c,'collection-job:'+sid,{**current,'state':'ready','finished':now()})
   audit(c,actor,'Prepared background website collection preview',sid)
  else:put(c,'collection-job:'+sid,{**current,'state':'failed','message':message})

def enqueue(c,shop,actor,url,force=False):
 """Record the job in the settings transaction; run it after sending the response."""
 state=job_status(c,shop['id']);same=state.get('website')==url
 if same and state.get('state')=='pending':return None
 raw=settings(c,'collection-job:'+shop['id'],{})
 if not force and same and (raw.get('state')=='ready' or state.get('state') in ('failed','limited') and now()-state.get('created',0)<900):return None
 if not force and preview(c,shop['id']).get('website')==url:return None
 if limited(c,'collection-scan:'+shop['id'],4):
  if force:raise HTTPException(429,'Please wait 15 minutes before scanning again.')
  put(c,'collection-job:'+shop['id'],{'id':uid(),'state':'limited','website':url,'created':now(),'message':'Your website is saved. Please wait 15 minutes before searching again.'})
  put(c,'collection-preview:'+shop['id'],{});return None
 token=uid()
 put(c,'collection-job:'+shop['id'],{'id':token,'state':'pending','website':url,'created':now(),'message':'We’re looking through your website. Carry on with setup; your collection preview will appear here when it is ready.'})
 put(c,'collection-preview:'+shop['id'],{})
 return BackgroundTask(run_job,shop['id'],actor['id'],url,token)

async def status_page(request:Request):
 shop=scope(request)
 with connect() as c:state=job_status(c,shop['id'])
 return core.JSONResponse({'state':state.get('state','idle'),'message':state.get('message',''),'dresses':state.get('dresses',0),'designers':state.get('designers',0)})

async def page(request:Request):
 shop=scope(request)
 # Read one consistent snapshot. Otherwise a fast worker can finish between
 # fetching the preview and rendering the job status, leaving no form or poll.
 with connect() as c:
  c.execute('BEGIN')
  result=preview(c,shop['id'])
  status=job_status(c,shop['id'])
  site=settings(c,'collection-site:'+shop['id'],'')
  designers=settings(c,'collection-designers:'+shop['id'],[])
 return core.render(request,'collection-import.html',shop=shop,tab='setup' if request.query_params.get('setup')=='1' else 'dresses',import_preview=result,collection_job=status,import_website=site,import_designers=designers,collection_auto_preview=True,import_setup=request.query_params.get('setup')=='1',notice=request.query_params.get('notice',''))

async def start(request:Request):
 shop=scope(request);d=await core.form(request);url=website(d.get('website'))
 if d.get('permission')!='on':raise ValueError('Confirm this is your boutique website and you have permission to reuse its collection details and photos.')
 with transaction() as c:
  put(c,'collection-site:'+shop['id'],url)
  task=enqueue(c,shop,core.current(request),url,force=True)
 response=core.redirect(core.workspace_root(request,shop)+'/collection-import'+('?setup=1' if d.get('setup')=='1' else ''))
 response.background=task
 return response

async def photo(request:Request,item_id:str):
 shop=scope(request)
 with connect() as c:
  result=preview(c,shop['id']);item=next((v for v in result.get('items',[]) if v['id']==item_id),None)
 if not item or not item['image']:raise HTTPException(404,'Preview photo not found.')
 with transaction() as c:blocked=limited(c,'collection-photo:'+shop['id'],100)
 if blocked:raise HTTPException(429,'Too many photo previews. Please try again later.')
 try:raw=await run_in_threadpool(image_bytes,item['image'],time.monotonic()+8)
 except (ValueError,OSError,http.client.HTTPException,Image.DecompressionBombError):raise HTTPException(404,'The website photo could not be read. You can upload it manually.')
 return core.Response(raw,media_type='image/jpeg',headers={'Cache-Control':'private, max-age=300'})

def apply(shop,user,token,selected,brands,data):
 with connect() as c:
  result=preview(c,shop['id']);existing=[dict(r) for r in c.execute('SELECT name,designer FROM dresses WHERE shop_id=?',(shop['id'],))];sources=settings(c,'collection-sources:'+shop['id'],{})
 if result.get('id')!=token:raise ValueError('This preview has expired or changed. Scan your website again.')
 if not selected and not brands:raise ValueError('Choose at least one designer or dress to import.')
 candidates={v['id']:v for v in result['items']}
 if any(v not in candidates for v in selected) or any(v not in result['designers'] for v in brands):raise ValueError('Choose entries from your current preview.')
 rows=[];skipped=0;failed=0;deadline=time.monotonic()+30
 keys={(v['name'].casefold(),v['designer'].casefold()) for v in existing}
 for ident in dict.fromkeys(selected):
  item=candidates[ident];name=clean(data.get('name_'+ident));designer=clean(data.get('designer_'+ident));description=clean(data.get('description_'+ident),2000)
  if not name:raise ValueError('Every selected dress needs a name.')
  amount=str(data.get('price_'+ident,'')).strip()
  if amount:
   try:
    value=Decimal(amount)
    if not value.is_finite() or not 0<=value<=1000000:raise InvalidOperation()
    price=int(value*100)
   except (ValueError,InvalidOperation):raise ValueError('Use a valid price in pounds, or leave it blank.')
  else:price=0
  key=(name.casefold(),designer.casefold());source=hashlib.sha256((item['source']+'\n'+item['name']).encode()).hexdigest()
  if key in keys or source in sources:skipped+=1;continue
  keys.add(key);raw=None
  if item['image'] and data.get('photo_'+ident)=='on':
   try:raw=image_bytes(item['image'],deadline)
   except (ValueError,OSError,http.client.HTTPException,Image.DecompressionBombError):failed+=1
  rows.append({'id':uid(),'name':name,'designer':designer,'description':description,'price':price,'raw':raw,'source':source})
 written=[];added=0
 try:
  with transaction() as c:
   actor=c.execute('SELECT * FROM users WHERE id=? AND active=1',(user['id'],)).fetchone()
   if not actor or actor['role'] not in ('owner','admin') or actor['role']=='owner' and actor['shop_id']!=shop['id']:raise HTTPException(403,'Your account no longer has permission to import this collection.')
   if actor['role']!='admin':
    from .trials import writable
    writable(c,shop['id'])
    if not c.execute('SELECT 1 FROM shops WHERE id=? AND active=1',(shop['id'],)).fetchone():raise HTTPException(403,'This boutique is not currently available.')
   # Recheck under the write lock so double submissions cannot create duplicates.
   current=preview(c,shop['id'])
   if current.get('id')!=token:raise ValueError('This preview has already been imported or replaced. Scan again if needed.')
   sources=settings(c,'collection-sources:'+shop['id'],{})
   for row in rows:
    if row['source'] in sources or c.execute('SELECT 1 FROM dresses WHERE shop_id=? AND lower(name)=lower(?) AND lower(designer)=lower(?)',(shop['id'],row['name'],row['designer'])).fetchone():skipped+=1;continue
    filename=uid()+'.jpg' if row['raw'] else ''
    if filename:
     path=core.DATA/'uploads'/filename;written.append(path);path.write_bytes(row['raw'])
    c.execute('INSERT INTO dresses(id,shop_id,name,designer,price,description,image) VALUES(?,?,?,?,?,?,?)',(row['id'],shop['id'],row['name'],row['designer'],row['price'],row['description'],filename));sources[row['source']]=row['id'];added+=1
   saved=settings(c,'collection-designers:'+shop['id'],[])
   saved_designers=list(dict.fromkeys([*saved,*brands,*(r['designer'] for r in rows if r['designer'])]))[:300]
   designer_count=len(saved_designers)-len(saved)
   put(c,'collection-designers:'+shop['id'],saved_designers)
   put(c,'collection-sources:'+shop['id'],sources);put(c,'collection-preview:'+shop['id'],{})
   audit(c,user,f'Imported website collection: {added} dresses; {skipped} duplicates skipped; {failed} photos unavailable',shop['id'])
 except Exception:
  for path in written:path.unlink(missing_ok=True)
  raise
 return f'{added} dresses added. {designer_count} new designer names saved. {skipped} duplicates skipped.'+(f' {failed} photos could not be downloaded; add those photos manually.' if failed else '')

async def save(request:Request):
 shop=scope(request);d=await core.form(request);raw=await request.form()
 if d.get('permission')!='on':raise ValueError('Confirm you have permission to reuse the selected details and photos.')
 message=await run_in_threadpool(apply,shop,core.current(request),d.get('preview'),raw.getlist('selected'),raw.getlist('designers'),d)
 target=core.workspace_root(request,shop)
 return core.redirect(target+('/onboarding?step=collection&notice=' if d.get('setup')=='1' else '?tab=dresses&notice=')+quote(message))

for prefix in ('/shop/{slug}','/admin/shops/{slug}'):
 router.add_api_route(prefix+'/collection-import',page,methods=['GET'])
 router.add_api_route(prefix+'/collection-import/status',status_page,methods=['GET'])
 router.add_api_route(prefix+'/collection-import/scan',start,methods=['POST'])
 router.add_api_route(prefix+'/collection-import/save',save,methods=['POST'])
 router.add_api_route(prefix+'/collection-import/photo/{item_id}',photo,methods=['GET'])
