import os,secrets,hmac,hashlib,json,re,sqlite3,threading,tempfile,zipfile,io
from pathlib import Path
from contextlib import asynccontextmanager
from datetime import date,datetime,timedelta
from decimal import Decimal,InvalidOperation
from urllib.parse import urlsplit,quote
from fastapi import FastAPI,Request,HTTPException
from fastapi.responses import HTMLResponse,RedirectResponse,JSONResponse,Response,FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.background import BackgroundTask
from jinja2 import Environment,FileSystemLoader,select_autoescape
from .store import *
from .booking import *
from . import mail,backups,alerts,push,access_help,trial_credit
ROOT=Path(__file__).parent
COOKIE_SECURE=os.environ.get('COOKIE_SECURE','true').lower()=='true'
HOSTS=set(os.environ.get('ALLOWED_HOSTS','bridebook.ivorydigital.uk,localhost,127.0.0.1,testserver').split(','))
env=Environment(loader=FileSystemLoader(ROOT/'templates'),autoescape=select_autoescape(['html']))
env.filters['recorded']=lambda ts:datetime.fromtimestamp(ts,TZ).strftime('%d %b %Y · %H:%M')
env.filters['pounds']=lambda v:f'£{v/100:,.2f}'
env.filters['from_json']=json.loads
env.filters['pretty_day']=lambda v: (v if isinstance(v,date) else date.fromisoformat(v)).strftime('%a %-d %b %Y')
env.filters['end_time']=lambda a:clock(minute(a['time'])+a['duration'])
env.filters['display_date']=lambda v,fmt:date.fromisoformat(v).strftime(fmt)
env.filters['initials']=lambda v: ''.join(x[0] for x in str(v).split()[:2]).upper()
env.filters['human_activity']=lambda v:re.sub(r'\b[a-f0-9]{32}\b','',str(v)).strip().replace('Created appointment','Appointment added').replace('Updated appointment','Appointment updated')
env.filters['stamp']=lambda v:datetime.fromtimestamp(v,TZ).strftime('%d %b %Y · %H:%M') if v else '—'
@asynccontextmanager
async def lifespan(app):
 init();stop=threading.Event();worker=None;backup_worker=None
 if os.environ.get('MAIL_WORKER','true')=='true':worker=threading.Thread(target=mail.run,args=(stop,),daemon=True);worker.start()
 if os.environ.get('BACKUP_WORKER','true')=='true':backup_worker=threading.Thread(target=backups.run,args=(stop,),daemon=True);backup_worker.start()
 notifier=None
 if os.environ.get('PUSH_WORKER',os.environ.get('MAIL_WORKER','true'))=='true':
  notifier=threading.Thread(target=push.run,args=(stop,),daemon=True);notifier.start()
 yield
 stop.set()
 if notifier:notifier.join(timeout=15)
 if worker:worker.join(timeout=25)
 if backup_worker:backup_worker.join(timeout=25)
app=FastAPI(lifespan=lifespan,docs_url=None,redoc_url=None,openapi_url=None)
app.mount('/static',StaticFiles(directory=ROOT/'static'),name='static')
def public_token(purpose):
 raw=f'{now()}:{secrets.token_hex(12)}';sig=hmac.new((DATA/'secret.key').read_bytes(),(purpose+raw).encode(),hashlib.sha256).hexdigest();return raw+':'+sig
def valid_token(value,purpose):
 try:
  ts,nonce,sig=value.split(':');raw=ts+':'+nonce
  return 0<=now()-int(ts)<7200 and hmac.compare_digest(sig,hmac.new((DATA/'secret.key').read_bytes(),(purpose+raw).encode(),hashlib.sha256).hexdigest())
 except (ValueError,TypeError):return False
def current(request):return getattr(request.state,'user',None)
def home(u):
 if u['role']=='admin':return '/admin'
 if u['role']=='bride':return '/bride'
 with connect() as c:shop=c.execute('SELECT slug FROM shops WHERE id=?',(u['shop_id'],)).fetchone()
 return '/shop/'+shop['slug'] if shop else '/login'
def workspace_root(request,shop):
 return ('/admin/shops/' if current(request) and current(request)['role']=='admin' else '/shop/')+shop['slug']
def shop_cookie(shop):return 'bb_shop_'+shop['id']
LEGACY_SHOP_ACTIONS={'settings','type','team','closure','appointment','appointment-action','bride','dress','waitlist','invoice'}
def redirect(path):return RedirectResponse(path,status_code=303)
class FormError(ValueError):
 def __init__(self,message,field=None):super().__init__(message);self.field=field
def render(request,template,**context):
 u=current(request);token=request.state.session['csrf'] if u else public_token(request.url.path)
 if u and u['shop_id'] and 'shop' not in context:
  with connect() as c:context['shop']=c.execute('SELECT * FROM shops WHERE id=?',(u['shop_id'],)).fetchone()
 scoped=getattr(request.state,'portal_shop',None)
 if scoped and 'shop' not in context:context['shop']=scoped
 shop=context.get('shop');root=workspace_root(request,shop) if shop else '/shop'
 from .branding import context as brand_context
 from .onboarding import progress,STEPS
 context.update(brand={},brand_css='',brand_colour='#563b50',trial_info=None)
 if shop:
  with connect() as c:
   context.update(brand_context(c,shop))
   if u and u['role'] in ('owner','staff') and getattr(request.state,'shop_portal',False) and u['shop_id']==shop['id']:
    context.update(can_install=installable(c,shop),pwa_member=digest('install:'+u['id'])[:20])
    if alerts.enabled(c,shop['id']):
     linked=c.execute('SELECT EXISTS(SELECT 1 FROM trial_installs i WHERE i.endpoint=d.endpoint) FROM pwa_devices d WHERE session=? AND person=?',(request.state.session['token'],u['id'])).fetchone()
     context.update(pwa=True,pwa_installed=bool(linked and linked[0]),pwa_linked=bool(linked),pwa_count=alerts.unread(c,u['id']))
   context['import_website']=settings(c,'collection-site:'+shop['id'],'')
   context['designer_names']=settings(c,'collection-designers:'+shop['id'],[])
   if u and u['role'] in ('owner','admin'):
    from .collection_import import job_status
    if 'collection_job' not in context:context['collection_job']=job_status(c,shop['id'])
   if u and u['role'] in ('owner','admin'):
    from .trials import status as trial_status
    context['trial_info']=trial_status(c,shop['id'])
    t=context['trial_info']
    if t and u['role']=='owner' and request.method=='GET' and template!='error.html' and t['state']=='trial' and not t['expired'] and not t['arranged'] and t['days']<=3 and not t['custom']:
     context['trial_prompt']=True
   if u and u['role'] in ('owner','admin'):
    setup=context.setdefault('setup_progress',progress(c,shop))
    if context.get('tab')=='overview':
     context['setup_step_title']=next((title for key,title,_ in STEPS if key==setup['next']),'Boutique setup')
 if u and u['role'] in ('admin','owner'):
  from .advanced import summary
  context['advanced']=summary(u)
  if template=='studio.html' and context.get('tab')=='overview' and u['role']=='owner' and context['advanced'] and context['advanced']['stage']=='Inventory enabled':
   from .orders import dashboard
   with connect() as c:context['order_alerts']=dashboard(c,u['shop_id'])
  if u['role']=='owner' and context['advanced'] and context['advanced']['stage']=='Inventory enabled':
   from .guides import progress as guide_progress
   with connect() as c:context['guides']=guide_progress(c,context['advanced']['id'])
 return HTMLResponse(env.get_template(template).render(request=request,user=u,csrf=token,base=BASE,version='2.0.1',public_layout=template in ('auth.html','book.html','trial-signup.html','trial-paused.html','email-check.html'),shop_root=root,shop_workspace=template in ('shop.html','studio.html','brief.html','onboarding.html','quick-setup.html','collection-import.html','readiness.html'),account_url=root+'/account' if u and u['role'] in ('owner','staff') else '/account',logout_url=root+'/logout' if u and u['role'] in ('owner','staff') else '/logout',**context))
def require_admin(request):
 if not current(request) or current(request)['role']!='admin':raise HTTPException(403,'Administrator access is required.')
def shop_for(request,c,ident=None):
 u=current(request)
 scoped=getattr(request.state,'portal_shop',None)
 if scoped:return scoped
 if u['role']=='admin':ident=ident or request.query_params.get('shop')
 else:ident=u['shop_id']
 s=c.execute('SELECT * FROM shops WHERE id=?',(ident,)).fetchone()
 if not s or c.execute('SELECT 1 FROM admin_bin WHERE shop=?',(ident,)).fetchone():raise HTTPException(404,'Shop not found.')
 return s
async def form(request):
 raw=await request.form();d=dict(raw);d['dress_ids']=raw.getlist('dress_ids');d['days']=raw.getlist('days');d['exclusive_days']=raw.getlist('exclusive_days');u=current(request);value=d.get('csrf','')
 if u:
  if not hmac.compare_digest(str(value).encode(),request.state.session['csrf'].encode()):raise HTTPException(403,'This form expired. Reload the page and try again.')
 elif not valid_token(value,request.url.path):raise HTTPException(403,'This form expired. Reload the page and try again.')
 origin=request.headers.get('origin')
 # Browsers can send Origin: null on navigation with no-referrer; the verified CSRF token remains mandatory.
 if origin and origin!='null' and origin!=BASE and origin!=str(request.base_url).rstrip('/'):raise HTTPException(403,'This form must be submitted from Bridebook.')
 if u and u['role']!='admin' and u['shop_id']:
  parts=request.url.path.strip('/').split('/')
  allowed=request.url.path in ('/login','/forgot','/activate','/account') or request.url.path.endswith(('/logout','/account','/forgot')) or len(parts)==2 and parts[0]=='shop' or len(parts)==3 and parts[0]=='shop' and parts[2] in ('trial','advanced')
  if not allowed:
   from .trials import writable
   with connect() as c:writable(c,u['shop_id'])
 request.state.return_setup=d.get('return_setup','')
 request.state.return_query={k:text(d.get('return_'+k),100) for k in ('date','view','staff','status','room','type','scope','q') if d.get('return_'+k)}
 return d
@app.middleware('http')
async def guard(request,call_next):
 path=request.url.path
 if request.url.hostname not in HOSTS:return HTMLResponse('Unknown host',status_code=400)
 try:body_length=int(request.headers.get('content-length','0') or 0)
 except ValueError:return HTMLResponse('Invalid request size',status_code=400)
 if body_length>6*1024*1024:return HTMLResponse('This file is too large (maximum 5 MB).',status_code=413)
 request.state.user=None;request.state.session=None;request.state.portal_shop=None;request.state.cookie_name='bb_session';request.state.shop_portal=False
 parts=path.strip('/').split('/')
 shop_portal=len(parts)>=2 and parts[0]=='shop' and parts[1] not in LEGACY_SHOP_ACTIONS
 admin_shop=len(parts)>=3 and parts[:2]==['admin','shops']
 if not path.startswith('/static'):
  with connect() as c:
   if shop_portal or admin_shop:
    slug=parts[1] if shop_portal else parts[2]
    shop=c.execute('SELECT * FROM shops WHERE slug=?',(slug,)).fetchone()
    if not shop or shop_portal and not shop['active'] or (not shop_portal and c.execute('SELECT 1 FROM admin_bin WHERE shop=?',(shop['id'],)).fetchone()):return HTMLResponse('This boutique is not currently available.',status_code=404)
    request.state.portal_shop=dict(shop);request.state.shop_portal=shop_portal
    if shop_portal:request.state.cookie_name=shop_cookie(shop)
   names=[request.state.cookie_name]
   # Old /shop links can migrate a single shop session, without changing admin authentication.
   if path.startswith('/shop') and not shop_portal and not request.cookies.get('bb_session'):
    names=[k for k in request.cookies if k.startswith('bb_shop_')]
   valid=[]
   for name in names:
    session=c.execute('SELECT s.*,u.active FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token=? AND s.expires>?',(digest(request.cookies.get(name,'')),now())).fetchone()
    if not session or not session['active']:continue
    u=c.execute('SELECT * FROM users WHERE id=?',(session['user_id'],)).fetchone();owner_shop=c.execute('SELECT active FROM shops WHERE id=?',(u['shop_id'],)).fetchone() if u['shop_id'] else None
    if not (u['role']=='admin' or owner_shop and owner_shop['active']):continue
    if shop_portal and (u['role'] not in ('owner','staff') or u['shop_id']!=request.state.portal_shop['id']):continue
    valid.append((dict(u),dict(session),name))
   if path=='/shop' and request.query_params.get('landing')=='1':
    valid=[entry for entry in valid if entry[0]['role'] in ('owner','staff') and entry[2]=='bb_shop_'+entry[0]['shop_id']]
   if len(valid)==1:request.state.user,request.state.session,request.state.cookie_name=valid[0]
  u=current(request)
  if path=='/shop' and request.method=='GET' and request.query_params.get('landing')=='1':
   return JSONResponse({'resume':bool(u and u['role'] in ('owner','staff'))},headers={'Cache-Control':'no-store'})
  if shop_portal:
   tail='/'.join(parts[2:])
   if not u and tail not in ('','forgot','worker.js','app.webmanifest'):
    return JSONResponse({'detail':'Shop sign-in required'},status_code=401) if tail.startswith('api/') else redirect('/shop/'+request.state.portal_shop['slug']+('?continue=trial' if tail=='trial' else ''))
  elif path.startswith(('/admin','/shop','/bride','/account','/api')):
   if not u and path.rstrip('/') not in ('/admin','/admin/forgot'):return JSONResponse({'detail':'Sign in required'},status_code=401) if path.startswith('/api') else redirect('/admin' if path.startswith('/admin') else '/login')
   if u and path.startswith('/admin') and u['role']!='admin':return HTMLResponse('Administrator access required',status_code=403)
   if path.startswith('/shop') and u['role'] not in ('admin','owner','staff'):return HTMLResponse('Shop access required',status_code=403)
   if path.startswith('/bride') and u['role']!='bride':return redirect(home(u))
 if len(parts)>=2 and parts[0]=='book' and parts[-1]!='thanks':
  from .trials import blocked as trial_blocked
  with connect() as c:
   public_shop=c.execute('SELECT * FROM shops WHERE slug=? AND active=1',(parts[1],)).fetchone()
   paused=public_shop and trial_blocked(c,public_shop['id'])
  if paused:
   response=JSONResponse({'error':'Online booking is temporarily unavailable. Please contact the boutique.'},status_code=503) if parts[-1]=='availability' else render(request,'trial-paused.html',shop=public_shop)
   response.status_code=503
  else:response=await call_next(request)
 else:response=await call_next(request)
 response.headers['X-Content-Type-Options']='nosniff';response.headers['Referrer-Policy']='no-referrer';response.headers['Cache-Control']='no-store'
 frame='*' if path.startswith('/book/') else "'none'"
 response.headers['Content-Security-Policy']=f"default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; font-src 'self' data:; frame-ancestors {frame}; form-action 'self'; base-uri 'self'; object-src 'none'"
 if path.startswith('/pay/') or re.fullmatch(r'/shop/[^/]+/trial',path):
  response.headers['Content-Security-Policy']=response.headers['Content-Security-Policy'].replace("form-action 'self'", "form-action 'self' https://checkout.stripe.com")
  response.headers['X-Robots-Tag']='noindex, nofollow'
 if not path.startswith('/book/'):response.headers['X-Frame-Options']='DENY'
 if COOKIE_SECURE:response.headers['Strict-Transport-Security']='max-age=31536000'
 return response
@app.exception_handler(ValueError)
async def invalid(request,exc):
 if 'application/json' in request.headers.get('accept',''):return JSONResponse({'error':str(exc),'field':getattr(exc,'field',None)},status_code=400)
 r=render(request,'error.html',error=str(exc));r.status_code=400;return r
@app.exception_handler(sqlite3.IntegrityError)
async def duplicate(request,exc):
 if 'application/json' in request.headers.get('accept',''):return JSONResponse({'error':'That account or shop code already exists, or the item is still in use.'},status_code=409)
 r=render(request,'error.html',error='That account or shop code already exists, or the item is still in use.');r.status_code=409;return r
@app.exception_handler(HTTPException)
async def http_error(request,exc):
 if 'application/json' in request.headers.get('accept',''):return JSONResponse({'error':str(exc.detail)},status_code=exc.status_code)
 r=render(request,'error.html',error=exc.detail);r.status_code=exc.status_code;return r
@app.get('/health')
def health():
 with connect() as c:c.execute('SELECT 1').fetchone()
 return {'status':'ok','version':'2.0.1'}
@app.get('/')
def index(request:Request):
 with connect() as c:ready=c.execute("SELECT 1 FROM users WHERE role='admin'").fetchone()
 if current(request):return redirect(home(current(request)))
 if not ready:return redirect('/setup')
 return HTMLResponse(env.get_template('landing.html').render())
@app.get('/setup')
def setup_page(request:Request):
 with connect() as c:ready=c.execute("SELECT 1 FROM users WHERE role='admin'").fetchone()
 return redirect('/admin') if ready else render(request,'auth.html',mode='setup')
@app.post('/setup')
async def setup(request:Request):
 d=await form(request);encoded=password_hash(d.get('password',''))
 if d.get('password')!=d.get('confirm'):raise ValueError('The two passwords must match.')
 with transaction() as c:blocked=limited(c,'setup:'+request.client.host,20)
 if blocked:raise HTTPException(429,'Too many attempts. Please try again in 15 minutes.')
 with transaction() as c:
  if c.execute("SELECT 1 FROM users WHERE role='admin'").fetchone():raise HTTPException(409,'Setup has already been completed.')
  p=DATA/'bootstrap-token.txt'
  if not p.exists() or not hmac.compare_digest(d.get('setup_key','').strip().encode(),p.read_text().strip().encode()):raise HTTPException(403,'The setup key is incorrect. Read bootstrap-token.txt on your TrueNAS.')
  ident=uid();c.execute("INSERT INTO users(id,email,name,role,password,created) VALUES(?,?,?,'admin',?,?)",(ident,ADMIN,'Mark · Ivory Digital',encoded,now()));audit(c,None,'Initial administrator created')
 (DATA/'bootstrap-token.txt').unlink(missing_ok=True)
 return saved_redirect('/admin')
@app.get('/login')
def login_page(request:Request):return redirect(home(current(request))) if current(request) else sign_in_page(request)

def sign_in_page(request, **context):
 saved=valid_token(request.cookies.get('ib_saved',''),'saved:'+request.url.path)
 response=render(request,'auth.html',mode='login',password_saved=saved,**context)
 if saved:response.delete_cookie('ib_saved',path=request.url.path)
 return response
@app.post('/admin')
@app.post('/login')
async def login(request:Request):
 d=await form(request);address=email(d.get('email',''));admin_login=request.url.path=='/admin'
 with transaction() as c:
  wait=0
  for key,cap in (('login:'+address,access_help.ATTEMPTS),('login-ip:'+request.client.host,150)):
   if limited(c,key,cap,access_help.WINDOW):
    wait=max(1,c.execute('SELECT reset FROM limits WHERE key=?',(key,)).fetchone()[0]-now()+1)
    break
  portal=getattr(request.state,'portal_shop',None) if request.state.shop_portal else None
  rows=c.execute("SELECT u.*,s.active AS shop_active,s.slug FROM users u LEFT JOIN shops s ON s.id=u.shop_id WHERE u.email=? AND (? IS NULL OR (u.shop_id=? AND u.role IN ('owner','staff')))",(address,portal['id'] if portal else None,portal['id'] if portal else None)).fetchall()
 if wait:
  minutes=(wait+59)//60
  response=render(request,'auth.html',mode='login',login_shop=portal,admin_login=admin_login,continue_trial=d.get('continue')=='trial',
                  problem=f"Too many sign-in attempts. Please wait {minutes} minute{'s' if minutes!=1 else ''} before trying again. You don’t need to request another password link.")
  response.status_code=429
  response.headers['Retry-After']=str(wait)
  return response
 matches=[u for u in rows if u['active'] and (not admin_login or u['role']=='admin') and (u['role']=='admin' or u['shop_active']) and (admin_login or not d.get('shop') or u['slug']==d['shop']) and password_ok(d.get('password',''),u['password'])]
 if not portal and any(u['role']=='admin' for u in matches):matches=[u for u in matches if u['role']=='admin']
 if not matches:
  # Perform a hash even for an unknown account.
  hashlib.scrypt(d.get('password','')[:200].encode(),salt=b'bridebook-timing',n=16384,r=8,p=1)
  message=('The administrator email or password is incorrect.' if admin_login else
           'Check the email and password for this boutique.' if portal else 'The email, password or shop code is incorrect.')
  response=render(request,'auth.html',mode='login',login_shop=portal,admin_login=admin_login,continue_trial=d.get('continue')=='trial',problem=message)
  response.status_code=401
  return response
 if len(matches)>1:raise ValueError('Open “I use more than one boutique” and enter the shop code from your welcome email.')
 u=matches[0];raw=secrets.token_urlsafe(32)
 with transaction() as c:
  # A reset, suspension or role change may have landed during password verification.
  fresh=c.execute('SELECT * FROM users WHERE id=?',(u['id'],)).fetchone()
  if not fresh or not fresh['active'] or any(fresh[k]!=u[k] for k in ('password','email','role','shop_id')):
   raise HTTPException(401,'Account details changed. Please sign in again.')
  if u['shop_id'] and not c.execute('SELECT 1 FROM shops WHERE id=? AND active=1',(u['shop_id'],)).fetchone():
   raise HTTPException(401,'This boutique is unavailable.')
  stamp=now()
  c.execute('DELETE FROM sessions WHERE expires<?',(stamp,))
  c.execute('INSERT INTO sessions VALUES(?,?,?,?)',(digest(raw),u['id'],secrets.token_urlsafe(32),stamp+7*86400))
  c.execute('DELETE FROM limits WHERE key=?',('login:'+address,))
  audit(c,u,'Signed in')
  trial_credit.on_sign_in(c,u,stamp)
  from .onboarding import destination
  target=destination(c,u)
 if portal and u['role']=='owner' and d.get('continue')=='trial':target='/shop/'+portal['slug']+'/trial'
 r=redirect(target);name=shop_cookie({'id':u['shop_id']}) if u['role'] in ('owner','staff') else 'bb_session';r.set_cookie(name,raw,max_age=7*86400,httponly=True,secure=COOKIE_SECURE,samesite='lax',path='/shop' if name!='bb_session' else '/');return r
@app.post('/logout')
async def logout(request:Request):
 await form(request)
 with transaction() as c:c.execute('DELETE FROM sessions WHERE token=?',(digest(request.cookies.get(request.state.cookie_name,'')),))
 target='/shop/'+request.state.portal_shop['slug'] if request.state.shop_portal else '/admin' if current(request)['role']=='admin' else '/login'
 r=redirect(target);r.delete_cookie(request.state.cookie_name,path='/shop' if request.state.shop_portal else '/');return r
def activation_form(request, token, problem=None):
 with connect() as c:valid=access_help.recipient(c,token) is not None
 if not valid:
  response=render(request,'auth.html',mode='invalid_link')
  response.status_code=400
 else:
  response=render(request,'auth.html',mode='activate',activation_token=token,problem=problem)
  if problem:response.status_code=400
 response.headers['X-Robots-Tag']='noindex, nofollow'
 return response

@app.get('/activate')
def activate_page(request:Request):
 return activation_form(request,request.query_params.get('token',''))

@app.post('/activate')
async def activate(request:Request):
 d=await form(request)
 token=d.get('token','')
 with connect() as c:valid=access_help.recipient(c,token) is not None
 if not valid:return activation_form(request,'')
 if d.get('password')!=d.get('confirm'):return activation_form(request,token,'The two passwords must match.')
 try:encoded=password_hash(d.get('password',''))
 except ValueError as exc:return activation_form(request,token,str(exc))
 with transaction() as c:
  activated=access_help.recipient(c,token)
  if activated:
   c.execute('UPDATE users SET password=? WHERE id=?',(encoded,activated['id']))
   clear_access(c,activated)
   # Only the verified email's sign-in counter. Keep the IP and reset limits.
   c.execute('DELETE FROM limits WHERE key=?',('login:'+activated['email'],))
   audit(c,activated,'Password set using single-use link')
 if not activated:return activation_form(request,'')
 path=home(activated) if activated['role']!='bride' else '/login'
 return saved_redirect(path)

def saved_redirect(path,created=True):
 response=redirect(path+('?created=1' if created else ''))
 response.set_cookie('ib_saved',public_token('saved:'+path),max_age=300,httponly=True,
                     secure=COOKIE_SECURE,samesite='lax',path=path)
 return response

def clear_access(c,user):
 revoke_links(c,user['id'])
 c.execute('DELETE FROM sessions WHERE user_id=?',(user['id'],))

@app.get('/admin/forgot')
@app.get('/forgot')
def forgot_page(request:Request):return render(request,'auth.html',mode='forgot',admin_login=request.url.path=='/admin/forgot')
@app.post('/admin/forgot')
@app.post('/forgot')
async def forgot(request:Request):
 d=await form(request)
 with transaction() as c:
  if limited(c,'forgot:'+request.client.host,10):raise HTTPException(429,'Please wait 15 minutes before requesting another link.')
  portal=getattr(request.state,'portal_shop',None) if request.state.shop_portal else None
  users=c.execute("SELECT * FROM users WHERE email=? AND active=1 AND NOT EXISTS (SELECT 1 FROM admin_bin WHERE shop=users.shop_id) AND (? IS NULL OR (shop_id=? AND role IN ('owner','staff')))",(text(d.get('email')).lower(),portal['id'] if portal else None,portal['id'] if portal else None)).fetchall()
  if request.url.path=='/admin/forgot':users=[u for u in users if u['role']=='admin']
  for u in users:
   if u['role']=='admin' or c.execute('SELECT 1 FROM shops WHERE id=? AND active=1',(u['shop_id'],)).fetchone():
    access_help.send_reset(c,u)
 return render(request,'auth.html',mode='forgot',admin_login=request.url.path=='/admin/forgot',login_shop=getattr(request.state,'portal_shop',None),requested=True)
@app.get('/account')
def account_page(request:Request):return render(request,'account.html')
@app.post('/account')
async def account_save(request:Request):
 d=await form(request);u=current(request)
 if not password_ok(d.get('current_password',''),u['password']):raise ValueError('Your current password is incorrect.')
 if d.get('password')!=d.get('confirm'):raise ValueError('The new passwords must match.')
 encoded=password_hash(d.get('password',''))
 with transaction() as c:
  if not c.execute('UPDATE users SET password=? WHERE id=? AND password=?',(encoded,u['id'],u['password'])).rowcount:
   raise HTTPException(409,'Your password changed. Please sign in again.')
  clear_access(c,u)
  audit(c,u,'Changed password and revoked sessions')
 return saved_redirect(home(u) if u['role']!='bride' else '/login',created=False)
from . import admin_bin
app.add_api_route('/admin/shop-removal',admin_bin.manage,methods=['POST'])
@app.get('/admin')
def admin_page(request:Request):
 if not current(request):return sign_in_page(request,admin_login=True)
 require_admin(request)
 tab=request.query_params.get('tab','overview')
 with connect() as c:
  # Render the directory and all its counts from one snapshot, even during a Stripe refresh.
  c.execute('BEGIN')
  shops=c.execute('SELECT s.*,(SELECT count(*) FROM users u WHERE u.shop_id=s.id AND u.role=\'bride\') AS brides FROM shops s ORDER BY name').fetchall()
  users=c.execute('SELECT u.*,s.name AS shop_name,s.slug FROM users u LEFT JOIN shops s ON s.id=u.shop_id ORDER BY u.created DESC').fetchall() if tab=='accounts' else []
  apps=c.execute('SELECT a.*,s.name AS shop_name,s.slug AS shop_slug,u.name AS bride_name FROM appointments a JOIN shops s ON s.id=a.shop_id JOIN users u ON u.id=a.bride_id WHERE NOT EXISTS(SELECT 1 FROM admin_bin b WHERE b.shop=a.shop_id) ORDER BY date DESC,time DESC LIMIT 500').fetchall() if tab=='appointments' else []
  invoices=c.execute('SELECT i.*,s.name AS shop_name FROM invoices i LEFT JOIN shops s ON s.id=i.shop_id ORDER BY created DESC').fetchall() if tab=='invoices' else []
  outbox=c.execute('SELECT * FROM outbox ORDER BY created DESC LIMIT 300').fetchall() if tab=='email' else []
  logs=c.execute('SELECT a.*,u.email FROM audit a LEFT JOIN users u ON u.id=a.actor ORDER BY a.id DESC LIMIT 300').fetchall()
  smtp=settings(c,'smtp',{});smtp={k:v for k,v in smtp.items() if k!='password'};smtp['has_password']=bool(settings(c,'smtp',{}).get('password'));billing=settings(c,'billing',{})
  removed={r['shop']:dict(r) for r in c.execute('SELECT * FROM admin_bin ORDER BY removed DESC')}
  if removed or tab=='bin':
   shops=[s for s in shops if (s['id'] in removed)==(tab=='bin')]
   users=[u for u in users if u['shop_id'] not in removed]
  stats={'shops':sum(s['active'] for s in shops),'brides':c.execute("SELECT count(*) FROM users WHERE role='bride' AND shop_id NOT IN (SELECT shop FROM admin_bin)").fetchone()[0],'awaiting':c.execute("SELECT count(*) FROM appointments WHERE status='requested' AND shop_id NOT IN (SELECT shop FROM admin_bin)").fetchone()[0],'unpaid':c.execute("SELECT coalesce(sum(amount),0) FROM invoices WHERE status='issued'").fetchone()[0],'mail':c.execute("SELECT count(*) FROM outbox WHERE status IN ('queued','failed','sending')").fetchone()[0]}
  from .trials import status as trial_status
  from .boutique_billing import config as checkout_config
  hidden_installs={r[0].removeprefix('hide-install:') for r in c.execute("SELECT key FROM settings WHERE key GLOB 'hide-install:*' AND value='true'")}
  rollout={r[0] for r in c.execute('SELECT scope FROM pwa_gate')}
  receipts={r['shop']:r['result'] for r in c.execute('''SELECT r.shop,CASE r.channel WHEN 'email' THEN 'Email '||o.status WHEN 'waiting' THEN 'Push pending' WHEN 'push' THEN 'Push accepted' WHEN 'read' THEN 'Opened' END AS result FROM trial_reminders r LEFT JOIN outbox o ON r.mail=o.id JOIN boutique_trials t ON t.shop_id=r.shop AND t.expires=r.deadline''')}
  trials=[{**dict(row),'push_enabled':'all' in rollout or row['shop_id'] in rollout,'reminder':receipts.get(row['shop_id']),**trial_status(c,row['shop_id'])} for row in c.execute('SELECT t.shop_id,s.name,s.slug FROM boutique_trials t JOIN shops s ON s.id=t.shop_id ORDER BY t.started DESC')]
  trials=[t for t in trials if (t['shop_id'] in removed)==(tab=='bin')]
  from .atelier import adoption
  from .admin_overview import overview
  directory=tab in ('shops','trials','overview','bin')
  usage=adoption(c,shops) if directory else {}
  access=access_help.diagnostics(c) if tab=='accounts' else {}
  credits={r['key'].removeprefix(trial_credit.PREFIX):json.loads(r['value']) for r in c.execute("SELECT key,value FROM settings WHERE key GLOB 'trial-credit:*'")} if directory and tab!='bin' else {}
  dashboard=overview(c,shops,trials,usage,tab,request.query_params,checkout_config()) if directory else None
  db_size=(DATA/'bridebook.sqlite3').stat().st_size
 return render(request,'admin.html',access=access,credits=credits,hidden_installs=hidden_installs,focus_shop=request.query_params.get('focus'),dashboard=dashboard,bin_count=len(removed),boutique_checkout_enabled=bool(checkout_config()),adoption=usage,trials=trials,tab=tab,shops=shops,users=users,appointments=apps,invoices=invoices,outbox=outbox,logs=logs,smtp=smtp,billing=billing,backup_config={**backups.DEFAULT,**settings_for_backup('backup_schedule')},backup_health=settings_for_backup('backup_health'),stats=stats,db_size=db_size,notice=request.query_params.get('notice',''))
@app.post('/admin/shop')
async def admin_shop(request:Request):
 d=await form(request);name=text(d.get('name'));slug=text(d.get('slug')).lower();address=email(d.get('email',''))
 if slug in LEGACY_SHOP_ACTIONS:raise ValueError('That shop code is reserved. Please add your boutique name, for example willow-bridal.')
 if not name or not re.fullmatch('[a-z0-9][a-z0-9-]{2,49}',slug):raise ValueError('Give the shop a name and a code of 3–50 lowercase letters, numbers or hyphens.')
 with transaction() as c:
  ident=d.get('id')
  if ident:
   if c.execute('SELECT 1 FROM admin_bin WHERE shop=?',(ident,)).fetchone():raise HTTPException(409,'Restore this boutique before editing.')
   c.execute('UPDATE shops SET name=?,slug=?,email=?,phone=?,address=?,active=? WHERE id=?',(name,slug,address,text(d.get('phone'),50),text(d.get('address'),500),int(d.get('active')=='on'),ident));audit(c,current(request),'Updated shop '+ident,ident)
  else:
   ident=uid();c.execute('INSERT INTO shops(id,name,slug,email,hours,created) VALUES(?,?,?,?,?,?)',(ident,name,slug,address,json.dumps(DEFAULT_HOURS),now()))
   for title,duration,colour in [('Bridal appointment',120,'rose'),('Second appointment',90,'gold'),('Dress fitting',60,'sage')]:c.execute('INSERT INTO types(id,shop_id,name,duration,colour) VALUES(?,?,?,?,?)',(uid(),ident,title,duration,colour))
   owner_mail=email(d.get('owner_email') or address);owner=uid();c.execute("INSERT INTO users(id,email,name,role,shop_id,created) VALUES(?,?,?,'owner',?,?)",(owner,owner_mail,text(d.get('owner_name')) or 'Boutique owner',ident,now()));u=c.execute('SELECT * FROM users WHERE id=?',(owner,)).fetchone();queue(c,owner_mail,'Your bridal workspace is ready',f"Your boutique workspace is ready. Choose your password using this one-use link:\n{invite(c,u)}\n\nShop code: {slug}",ident,owner);audit(c,current(request),'Created shop '+ident,ident)
 return redirect('/admin?tab=shops&notice=Shop+saved')
@app.post('/admin/user')
async def admin_user(request:Request):
 d=await form(request);u=current(request)
 with transaction() as c:
  target=c.execute('SELECT * FROM users WHERE id=?',(d.get('id'),)).fetchone()
  if not target:raise HTTPException(404,'Account not found.')
  if c.execute('SELECT 1 FROM admin_bin WHERE shop=?',(target['shop_id'],)).fetchone():raise HTTPException(409,'Restore this boutique before editing its team.')
  if target['role']=='admin':raise ValueError('Use My account to change the administrator password. The administrator cannot be disabled here.')
  action=d.get('action')
  from .working import account_guard
  if action=='edit':
   new_role=d.get('role',target['role'])
   if new_role not in (('bride',) if target['role']=='bride' else ('owner','staff')):raise ValueError('Choose a valid role for this account.')
   account_guard(c,target,role=new_role)
   if not text(d.get('name')):raise ValueError('Add the account holder’s name.')
   c.execute('UPDATE users SET name=?,email=?,phone=?,wedding=?,role=? WHERE id=?',(text(d.get('name')),email(d.get('email','')),text(d.get('phone'),50),text(d.get('wedding'),10),new_role,target['id']))
   clear_access(c,target)
  elif action=='toggle':
   account_guard(c,target,active=not target['active'])
   c.execute('UPDATE users SET active=1-active WHERE id=?',(target['id'],))
   clear_access(c,target)
  elif action=='revoke':c.execute('DELETE FROM sessions WHERE user_id=?',(target['id'],))
  elif action=='reset':
   if not target['active'] or not c.execute('SELECT 1 FROM shops WHERE id=? AND active=1',(target['shop_id'],)).fetchone():
    raise ValueError('Enable the boutique and account before sending a password link.')
   access_help.send_reset(c,target)
  elif action=='anonymise':
   if target['role']!='bride':raise ValueError('Only bride accounts can be anonymised here.')
   c.execute('DELETE FROM visit_updates WHERE appointment_id IN (SELECT id FROM appointments WHERE bride_id=?)',(target['id'],))
   c.execute('DELETE FROM fitting_records WHERE bride_id=?',(target['id'],))
   c.execute('DELETE FROM bride_profiles WHERE user_id=?',(target['id'],));c.execute('DELETE FROM visit_favourites WHERE appointment_id IN (SELECT id FROM appointments WHERE bride_id=?)',(target['id'],))
   c.execute("UPDATE users SET name='Removed customer',email=?,phone='',wedding='',notes='',password=NULL,active=0 WHERE id=?",(uid()+'@removed.invalid',target['id']));c.execute("UPDATE appointments SET notes='',staff_notes='' WHERE bride_id=?",(target['id'],));c.execute('DELETE FROM outbox WHERE user_id=?',(target['id'],));c.execute('DELETE FROM waitlist WHERE user_id=?',(target['id'],));c.execute('DELETE FROM favourites WHERE user_id=?',(target['id'],));c.execute('DELETE FROM sessions WHERE user_id=?',(target['id'],));c.execute('DELETE FROM tokens WHERE user_id=?',(target['id'],))
  else:raise ValueError('Choose an account action.')
  audit(c,u,action+' account '+target['id'],target['shop_id'])
 if action=='reset':return redirect('/admin?tab=accounts&notice=Password+email+queued.+Only+the+newest+link+works.')
 return redirect('/admin?tab=accounts&notice=Account+updated')
@app.post('/admin/smtp')
async def smtp_save(request:Request):
 d=await form(request)
 if d.get('security') not in ('starttls','ssl'):raise ValueError('Choose STARTTLS or SSL/TLS.')
 try:port=int(d.get('port','587'))
 except ValueError:raise ValueError('Enter the SMTP port number.')
 if not 1<=port<=65535:raise ValueError('Enter a valid SMTP port.')
 host=text(d.get('host'))
 if not re.fullmatch(r'[A-Za-z0-9.-]+',host):raise ValueError('Enter the SMTP server hostname without https://.')
 sender=email(d.get('from_email',ADMIN))
 with transaction() as c:
  previous=settings(c,'smtp',{});password=d.get('smtp_password','');encrypted=cipher().encrypt(password.encode()).decode() if password else previous.get('password','')
  put(c,'smtp',{'host':host,'port':port,'security':d['security'],'username':text(d.get('username')),'password':encrypted,'from_email':sender,'enabled':d.get('enabled')=='on'});audit(c,current(request),'Updated email configuration')
 return redirect('/admin?tab=email&notice=Email+settings+saved')
@app.post('/admin/test-email')
async def test_email(request:Request):
 d=await form(request);to=email(d.get('recipient',ADMIN))
 with transaction() as c:queue(c,to,'Bridebook · email test','Your Bridebook email delivery is working. This test was requested from the administrator panel.');audit(c,current(request),'Queued email test')
 return redirect('/admin?tab=email&notice=Test+queued.+Check+delivery+history')
@app.post('/admin/mail')
async def admin_mail(request:Request):
 d=await form(request);subject=text(d.get('subject'),180);body=text(d.get('body'),15000)
 if not subject or not body:raise ValueError('Add a subject and a message.')
 with transaction() as c:
  if d.get('shop_id')=='all':
   if d.get('confirm')!='on':raise ValueError('Tick the confirmation before sending to every active shop owner.')
   recipients=c.execute("SELECT u.* FROM users u JOIN shops s ON s.id=u.shop_id WHERE u.role='owner' AND u.active=1 AND s.active=1").fetchall()
  else:recipients=c.execute("SELECT * FROM users WHERE shop_id=? AND role='owner' AND active=1 AND NOT EXISTS (SELECT 1 FROM admin_bin WHERE shop=users.shop_id)",(d.get('shop_id'),)).fetchall()
  if not recipients:raise ValueError('There are no active owners for that selection.')
  for u in recipients:queue(c,u['email'],subject,body,u['shop_id'],u['id'])
  audit(c,current(request),'Queued notice to '+str(len(recipients))+' shop owners')
 return redirect('/admin?tab=email&notice=Notice+queued')
@app.post('/admin/outbox')
async def outbox_action(request:Request):
 d=await form(request)
 with transaction() as c:
  if d.get('action')=='retry':c.execute("UPDATE outbox SET status='queued',attempts=0,error='',next_attempt=? WHERE id=? AND status='failed'",(now(),d.get('id')))
  elif d.get('action')=='cancel':c.execute("UPDATE outbox SET status='cancelled' WHERE id=? AND status IN ('failed','queued')",(d.get('id'),))
  audit(c,current(request),'Changed email queue '+text(d.get('id')))
 return redirect('/admin?tab=email')
@app.post('/admin/invoice')
async def invoice_create(request:Request):
 d=await form(request)
 try:
  amount=Decimal(d.get('amount',''))
  if not amount.is_finite() or amount<=0 or amount>1000000:raise ValueError()
  pence=int(amount*100)
  if Decimal(pence)!=amount*100:raise ValueError()
 except (InvalidOperation,ValueError,OverflowError):raise ValueError('Enter a positive invoice total with no more than two decimal places.')
 try:date.fromisoformat(d.get('due',''))
 except ValueError:raise ValueError('Choose a payment due date.')
 with transaction() as c:
  shop=c.execute('SELECT * FROM shops WHERE id=?',(d.get('shop_id'),)).fetchone()
  if not shop or c.execute('SELECT 1 FROM admin_bin WHERE shop=?',(shop['id'],)).fetchone():raise ValueError('Choose a shop to invoice.')
  description=text(d.get('description'),4000)
  if not description:raise ValueError('Add an invoice description.')
  sequence=int(settings(c,'invoice_sequence',0))+1;put(c,'invoice_sequence',sequence);ident=uid();number=f'ID-{date.today().year}-{sequence:05}'
  c.execute('INSERT INTO invoices(id,number,shop_id,recipient,name,description,amount,due,created) VALUES(?,?,?,?,?,?,?,?,?)',(ident,number,shop['id'],email(d.get('recipient') or shop['email']),shop['name'],description,pence,d['due'],now()));audit(c,current(request),'Created draft invoice '+number,shop['id'])
 return redirect('/admin?tab=invoices&notice=Draft+invoice+created')
@app.post('/admin/invoice-action')
async def invoice_action(request:Request):
 d=await form(request)
 with transaction() as c:
  row=c.execute('SELECT * FROM invoices WHERE id=?',(d.get('id'),)).fetchone()
  if not row:raise HTTPException(404,'Invoice not found.')
  action=d.get('action')
  if action=='issue':
   if c.execute('SELECT 1 FROM admin_bin WHERE shop=?',(row['shop_id'],)).fetchone():raise HTTPException(409,'Restore this boutique before issuing an invoice.')
   if row['status']!='draft':raise ValueError('Only draft invoices can be issued.')
   c.execute("UPDATE invoices SET status='issued',issued=? WHERE id=?",(now(),row['id']));billing=settings(c,'billing',{})
   queue(c,row['recipient'],'Invoice '+row['number']+' · Ivory Digital',f"Invoice {row['number']}\nTo: {row['name']}\n{row['description']}\nTotal: GBP {row['amount']/100:.2f}\nDue: {row['due']}\n\n{billing.get('payment','Please contact admin@ivorydigital.uk for payment details.')}\n\nA printable PDF is attached.",row['shop_id'],invoice=row['id'])
  elif action=='paid':
   if row['status']!='issued':raise ValueError('Only issued invoices can be marked paid.')
   c.execute("UPDATE invoices SET status='paid',paid=? WHERE id=?",(now(),row['id']));queue(c,row['recipient'],'Payment recorded · '+row['number'],f"Thank you. Payment of GBP {row['amount']/100:.2f} has been recorded against {row['number']}.",row['shop_id'])
  elif action=='void':
   if row['status'] not in ('draft','issued'):raise ValueError('Paid or already void invoices cannot be voided here.')
   c.execute("UPDATE invoices SET status='void' WHERE id=?",(row['id'],));c.execute("UPDATE outbox SET status='cancelled' WHERE invoice_id=? AND status='queued'",(row['id'],))
  else:raise ValueError('Choose an invoice action.')
  audit(c,current(request),action+' invoice '+row['number'],row['shop_id'])
 return redirect('/admin?tab=invoices&notice=Invoice+updated')
@app.get('/admin/invoice/{ident}')
def invoice_download(request:Request,ident:str):
 with connect() as c:row=c.execute('SELECT * FROM invoices WHERE id=?',(ident,)).fetchone()
 if not row:raise HTTPException(404,'Invoice not found.')
 return Response(mail.invoice_pdf(row),media_type='application/pdf',headers={'Content-Disposition':f'inline; filename="{row["number"]}.pdf"'})
@app.post('/admin/billing')
async def billing_save(request:Request):
 d=await form(request)
 with transaction() as c:put(c,'billing',{'payment':text(d.get('payment'),2000)});audit(c,current(request),'Updated invoice payment instructions')
 return redirect('/admin?tab=invoices&notice=Payment+instructions+saved')
def settings_for_backup(key):
 with connect() as c:return settings(c,key,{})
@app.post('/admin/backup')
async def backup(request:Request):
 await form(request)
 with transaction() as c:audit(c,current(request),'Downloaded verified full backup')
 from starlette.concurrency import run_in_threadpool
 archive,result=await run_in_threadpool(backups.create_backup);backups.record_result(result,'download',archive)
 return FileResponse(archive,filename='bridebook2026-backup-'+today().isoformat()+'.zip',background=BackgroundTask(archive.unlink,missing_ok=True))
@app.post('/admin/backup-check')
async def backup_check(request:Request):
 await form(request)
 from starlette.concurrency import run_in_threadpool
 try:await run_in_threadpool(backups.recovery_check)
 except Exception as exc:
  if isinstance(exc,ValueError) and 'Another backup' in str(exc):raise
  import logging
  logging.getLogger('bridebook').error('Recovery verification failed (%s)',type(exc).__name__)
  backups.record_result({'status':'failed'},'recovery check')
  raise ValueError('Recovery verification failed. Live data was left untouched. Check available disk space, permissions and the server logs before relying on this backup.')
 with transaction() as c:audit(c,current(request),'Verified isolated backup recovery')
 return redirect('/admin?tab=system&notice=Backup+restored+and+verified+in+isolation.+Live+data+was+left+untouched.')
@app.post('/admin/backup-settings')
async def backup_settings(request:Request):
 d=await form(request);clock_=d.get('time','03:00');minute(clock_);keep=int(d.get('keep',14))
 if not 1<=keep<=90:raise ValueError('Keep between 1 and 90 scheduled backups.')
 with transaction() as c:put(c,'backup_schedule',{'enabled':d.get('enabled')=='on','time':clock_,'keep':keep});audit(c,current(request),'Updated scheduled backup settings')
 return redirect('/admin?tab=system&notice=Daily+backup+settings+saved')
@app.get('/shop')
def shop_page(request:Request):
 if request.url.path=='/shop':
  with connect() as c:shop=shop_for(request,c)
  return redirect(workspace_root(request,shop)+'?tab='+quote(request.query_params.get('tab','overview')))
 from .studio import workspace
 return workspace(request)
def shop_url(request,shop,tab='diary',notice='Saved'):
 if getattr(request.state,'return_setup',''):
  from .onboarding import KEYS
  if request.state.return_setup in KEYS:return workspace_root(request,shop)+'/onboarding?step='+request.state.return_setup+'&notice='+quote(notice)
 url=workspace_root(request,shop)+'?tab='+tab+'&notice='+quote(notice)
 for key,value in getattr(request.state,'return_query',{}).items():
  if key=='date':
   try:date.fromisoformat(value)
   except ValueError:continue
  if key=='scope' and value!='all':continue
  if key=='view' and value not in ('week','day','agenda'):continue
  url+='&'+key+'='+quote(value)
 return url
def owner_only(request):
 if current(request)['role'] not in ('owner','admin'):raise HTTPException(403,'Only the shop owner can change settings or staff access.')
@app.post('/shop/settings')
async def shop_settings(request:Request):
 owner_only(request);d=await form(request);collection_task=None
 try:rooms=int(d.get('rooms',2))
 except ValueError:raise FormError('Enter a whole number of fitting rooms.','rooms')
 try:buffer=int(d.get('buffer',15))
 except ValueError:raise FormError('Enter a whole number of minutes between visits.','buffer')
 if not 1<=rooms<=20:raise FormError('Use between 1 and 20 fitting rooms.','rooms')
 if not 0<=buffer<=120:raise FormError('Use a buffer of 0–120 minutes.','buffer')
 hours=[]
 for i in range(7):
  start=d.get(f'from{i}','09:00');end=d.get(f'to{i}','17:00');open_=d.get(f'open{i}')=='on'
  if minute(start)>=minute(end) and open_:raise FormError('Closing time must be later than opening time.',f'to{i}')
  hours.append({'open':open_,'from':start,'to':end})
 with transaction() as c:
  shop=shop_for(request,c,d.get('shop_id'));largest=c.execute("SELECT max(room) FROM appointments WHERE shop_id=? AND date>=? AND status IN ('requested','confirmed')",(shop['id'],today().isoformat())).fetchone()[0] or 1
  if rooms<largest:raise ValueError('Move upcoming appointments out of the rooms you want to remove first.')
  if not text(d.get('name')):raise FormError('Add your boutique name.','name')
  try:email(d.get('email',''))
  except ValueError as exc:raise FormError(str(exc),'email')
  c.execute('UPDATE shops SET name=?,email=?,phone=?,address=?,rooms=?,buffer=?,hours=? WHERE id=?',(text(d.get('name')),email(d.get('email','')),text(d.get('phone'),50),text(d.get('address'),500),rooms,buffer,json.dumps(hours),shop['id']));audit(c,current(request),'Updated boutique hours and details')
  if d.get('save_next')=='details' and d.get('return_setup')=='details':
   if not any(h['open'] for h in hours):raise ValueError('Choose at least one open day before continuing.')
   from .onboarding import progress
   state=progress(c,shop)
   state['done']=list(dict.fromkeys([*state['done'],'details']))
   state['deferred']=False
   put(c,'onboarding:'+shop['id'],state)
   request.state.return_setup='visits'
  if 'website' in d:
   from .collection_import import website,enqueue,invalidate
   previous=settings(c,'collection-site:'+shop['id'],'')
   try:site=website(d['website']) if d['website'].strip() else ''
   except ValueError as exc:raise FormError(str(exc),'website')
   put(c,'collection-site:'+shop['id'],site)
   if site:collection_task=enqueue(c,shop,current(request),site)
   elif previous:invalidate(c,shop['id'])
  if d.get('advanced_settings'):
   reminder=int(d.get('reminder_hours',24));exclusive_days=[int(x) for x in d['exclusive_days']]
   if reminder not in (0,12,24,48,72) or any(x not in range(7) for x in exclusive_days):raise ValueError('Choose valid reminder timing and exclusive days.')
   c.execute('UPDATE shops SET reminder_hours=?,auto_confirm=?,exclusive_days=?,tagline=? WHERE id=?',(reminder,int(d.get('auto_confirm')=='on'),json.dumps(exclusive_days),text(d.get('tagline')),shop['id']))
   if reminder==0:c.execute("UPDATE outbox SET status='cancelled' WHERE shop_id=? AND category='reminder' AND status='queued'",(shop['id'],))
 notice='Boutique settings saved. We’re looking for your website collection in the background. Carry on with setup.' if collection_task else 'Boutique settings saved. Existing appointments are unchanged.'
 response=redirect(shop_url(request,shop,'settings',notice));response.background=collection_task
 return response
@app.post('/shop/type')
async def type_save(request:Request):
 owner_only(request);d=await form(request);duration=int(d.get('duration',120));guests=int(d.get('guests',3));name=text(d.get('name'))
 if not name or duration%15 or not 15<=duration<=480 or not 0<=guests<=20:raise ValueError('Use a visit name, duration of 15–480 minutes in 15-minute steps, and 0–20 guests.')
 with transaction() as c:
  shop=shop_for(request,c,d.get('shop_id'))
  if d.get('id'):c.execute('UPDATE types SET name=?,duration=?,guests=?,active=? WHERE id=? AND shop_id=?',(name,duration,guests,int(d.get('active')=='on'),d['id'],shop['id']))
  else:
   new_id=uid();c.execute('INSERT INTO types(id,shop_id,name,duration,guests) VALUES(?,?,?,?,?)',(new_id,shop['id'],name,duration,guests))
  ident=d.get('id') or new_id
  if d.get('advanced_type'):
   colour=d.get('colour','rose');days=[int(x) for x in d['days']];extra=int(d.get('sunday_extra',0))
   if colour not in COLOURS or not days or any(x not in range(7) for x in days) or not 0<=extra<=10:raise ValueError('Choose a colour, at least one weekday and a valid Sunday guest allowance.')
   c.execute('UPDATE types SET colour=?,exclusive=?,days=?,public=?,description=?,sunday_extra=? WHERE id=? AND shop_id=?',(colour,int(d.get('exclusive')=='on'),json.dumps(days),int(d.get('public')=='on'),text(d.get('description'),1000),extra,ident,shop['id']))
  audit(c,current(request),'Updated appointment types')
 return redirect(shop_url(request,shop,'settings'))
@app.post('/shop/team')
async def team_save(request:Request):
 owner_only(request);d=await form(request)
 with transaction() as c:
  shop=shop_for(request,c,d.get('shop_id'))
  if d.get('id'):
   target=c.execute("SELECT * FROM users WHERE id=? AND shop_id=? AND role IN ('owner','staff')",(d['id'],shop['id'])).fetchone()
   if not target:raise ValueError('Choose a team member from this boutique.')
   if d.get('action')=='profile':
    name=text(d.get('name'));title=text(d.get('job_title'))
    if not name or not title:raise ValueError('Add the team member’s name and job title.')
    c.execute('UPDATE users SET name=?,job_title=? WHERE id=?',(name,title,target['id']));audit(c,current(request),'Updated team profile',shop['id'])
    return redirect(shop_url(request,shop,'settings','Team profile saved'))
   if target['role']!='staff':raise ValueError('The boutique owner cannot be disabled here.')
   from .working import account_guard
   account_guard(c,target,active=not target['active'])
   c.execute('UPDATE users SET active=1-active WHERE id=?',(target['id'],))
   clear_access(c,target)
  else:
   name=text(d.get('name'));address=email(d.get('email',''))
   if not name:raise ValueError('Add the staff member’s name.')
   ident=uid();c.execute("INSERT INTO users(id,email,name,role,shop_id,created) VALUES(?,?,?,'staff',?,?)",(ident,address,name,shop['id'],now()));c.execute('UPDATE users SET job_title=? WHERE id=?',(text(d.get('job_title') or 'Bridal stylist'),ident));u=c.execute('SELECT * FROM users WHERE id=?',(ident,)).fetchone();queue(c,address,'Your bridal shop staff account',f"Choose your password: {invite(c,u)}\nShop code: {shop['slug']}",shop['id'],ident)
  audit(c,current(request),'Updated staff access')
 return redirect(shop_url(request,shop,'settings'))
@app.post('/shop/closure')
async def closure(request:Request):
 owner_only(request);d=await form(request)
 with transaction() as c:
  shop=shop_for(request,c,d.get('shop_id'))
  if d.get('remove'):c.execute('DELETE FROM closures WHERE id=? AND shop_id=?',(d['remove'],shop['id']))
  else:date.fromisoformat(d.get('date',''));c.execute('INSERT INTO closures VALUES(?,?,?,?)',(uid(),shop['id'],d['date'],text(d.get('reason'),500)))
  audit(c,current(request),'Changed closed dates (existing bookings retained)')
 return redirect(shop_url(request,shop,'settings','Closed dates saved. Review any existing appointments on those dates.'))
@app.post('/shop/appointment')
async def appointment_add(request:Request):
 d=await form(request)
 with transaction() as c:
  shop=shop_for(request,c,d.get('shop_id'));bride=c.execute("SELECT * FROM users WHERE id=? AND shop_id=? AND role='bride' AND active=1",(d.get('bride_id'),shop['id'])).fetchone() if d.get('bride_id') else None
  if d.get('bride_id') and not bride:raise ValueError('Choose a bride from this boutique.')
  create_booking(c,shop,d,bride,current(request));audit(c,current(request),'Staff added an appointment')
 return redirect(shop_url(request,shop,'diary','Appointment request added'))
@app.post('/shop/appointment-action')
async def appointment_action(request:Request):
 d=await form(request);action=d.get('action')
 with transaction() as c:
  shop=shop_for(request,c,d.get('shop_id'));row=c.execute('SELECT * FROM appointments WHERE id=? AND shop_id=?',(d.get('id'),shop['id'])).fetchone()
  if not row:raise HTTPException(404,'Appointment not found.')
  bride=c.execute('SELECT * FROM users WHERE id=?',(row['bride_id'],)).fetchone()
  if action=='reschedule' and row['status'] not in ('requested','confirmed'):raise ValueError('Only an active visit can be moved. Create a new appointment instead.')
  if action=='notes':c.execute('UPDATE appointments SET staff_notes=? WHERE id=?',(text(d.get('staff_notes'),5000),row['id']))
  elif action=='reschedule':edit_booking(c,shop,row,{**d,'type_id':row['type_id'],'guests':row['guests'],'notes':row['notes'],'status':'requested'},current(request))
  elif action=='correct-attendance':
   correct_attendance(c,shop,row,d.get('notify')=='on')
  elif action in ('confirmed','attended','cancelled','no-show'):
   if row['status'] not in ('requested','confirmed'):raise ValueError('This appointment has already been completed or cancelled. Create a new visit if needed.')
   from .payments import check_visit
   check_visit(c,row['id'],action,row['type_id'])
   if action in ('attended','no-show'):record_attendance(c,row,action)
   c.execute('UPDATE appointments SET status=?,updated=?,revision=revision+1 WHERE id=?',(action,now(),row['id']))
   if action in ('cancelled','attended','no-show'):c.execute("UPDATE outbox SET status='cancelled' WHERE appointment_id=? AND status='queued'",(row['id'],))
   if action in ('confirmed','cancelled'):queue(c,bride['email'],f'Bridal appointment {action}',f"Your visit on {row['date']} at {row['time']} UK time is {action}.\n\nYour boutique: {shop['name']} · {shop['email']}\nYour account: {BASE}/login",shop['id'],bride['id'],appointment=row['id'])
  else:raise ValueError('Choose an appointment action.')
  audit(c,current(request),action+' appointment '+row['id'],shop['id'])
 return redirect(shop_url(request,shop))
@app.post('/shop/bride')
async def bride_save(request:Request):
 d=await form(request)
 with transaction() as c:
  shop=shop_for(request,c,d.get('shop_id'));target=c.execute("SELECT * FROM users WHERE id=? AND shop_id=? AND role='bride'",(d.get('id'),shop['id'])).fetchone()
  if not target:raise HTTPException(404,'Bride not found.')
  c.execute('UPDATE users SET notes=? WHERE id=?',(text(d.get('notes'),5000),target['id']));audit(c,current(request),'Updated private bride notes '+target['id'])
 return redirect(shop_url(request,shop,'brides'))
@app.post('/shop/dress')
async def dress_save(request:Request):
 d=await form(request);name=text(d.get('name'))
 if not name:raise FormError('Add a dress name.','name')
 try:price=int(Decimal(d.get('price','0'))*100)
 except (InvalidOperation,ValueError,OverflowError):raise FormError('Enter a valid dress price.','price')
 if not 0<=price<=100000000:raise FormError('Enter a valid dress price.','price')
 image=None;upload=d.get('image')
 if upload and getattr(upload,'filename',''):
  from PIL import Image,ImageOps
  raw=await upload.read(5*1024*1024+1)
  if len(raw)>5*1024*1024:raise FormError('Choose a dress image smaller than 5 MB.','image')
  try:
   im=Image.open(io.BytesIO(raw))
   if im.width*im.height>20000000:raise ValueError()
   im=ImageOps.exif_transpose(im).convert('RGB');im.thumbnail((1600,1600));image=uid()+'.jpg';im.save(DATA/'uploads'/image,quality=85)
  except Exception:raise FormError('Choose a valid JPEG, PNG or WebP image under 20 megapixels.','image')
 with transaction() as c:
  shop=shop_for(request,c,d.get('shop_id'));ident=d.get('id') or uid()
  if d.get('id'):
   old=c.execute('SELECT * FROM dresses WHERE id=? AND shop_id=?',(ident,shop['id'])).fetchone()
   if not old:raise HTTPException(404,'Dress not found.')
   c.execute('UPDATE dresses SET name=?,designer=?,price=?,size=?,description=?,image=?,active=? WHERE id=?',(name,text(d.get('designer')),price,text(d.get('size')),text(d.get('description'),2000),image or old['image'],int(d.get('active')=='on'),ident))
  else:c.execute('INSERT INTO dresses(id,shop_id,name,designer,price,size,description,image) VALUES(?,?,?,?,?,?,?,?)',(ident,shop['id'],name,text(d.get('designer')),price,text(d.get('size')),text(d.get('description'),2000),image or ''))
  from .journey import future_date
  first=future_date(d.get('unavailable_from'));last=future_date(d.get('unavailable_until'));kind=d.get('stock_kind','Made to order')
  if bool(first)!=bool(last) or first and last<first:raise ValueError('Choose both sample-unavailable dates, ending on or after the first date.')
  if kind not in ('Made to order','Sample sale','Off the peg'):raise ValueError('Choose a valid gown type.')
  c.execute('UPDATE dresses SET colour=?,location=?,stock_kind=?,unavailable_from=?,unavailable_until=? WHERE id=? AND shop_id=?',(text(d.get('colour'),80),text(d.get('location'),100),kind,first,last,ident,shop['id']))
  if 'silhouette' in d:
   key='silhouettes:'+shop['id']
   silhouettes=settings(c,key,{})
   silhouettes[ident]=text(d['silhouette'],60)
   put(c,key,silhouettes)
  audit(c,current(request),'Saved dress '+ident,shop['id'])
 return redirect(shop_url(request,shop,'dresses'))
@app.get('/image/{ident}')
def image_file(request:Request,ident:str):
 with connect() as c:
  row=c.execute('SELECT d.*,s.active AS shop_active FROM dresses d JOIN shops s ON s.id=d.shop_id WHERE d.id=?',(ident,)).fetchone();u=current(request)
  allowed=row and (u and u['role']=='admin' or row['shop_active'] and (row['active'] or u and u['role'] in ('owner','staff') and u['shop_id']==row['shop_id']))
 if not allowed or not row['image']:raise HTTPException(404,'Image not found.')
 return FileResponse(DATA/'uploads'/row['image'],media_type='image/jpeg')
@app.post('/shop/waitlist')
async def waitlist_update(request:Request):
 d=await form(request)
 if d.get('status') not in ('waiting','contacted','booked','closed'):raise ValueError('Choose a waitlist status.')
 with transaction() as c:
  shop=shop_for(request,c,d.get('shop_id'));c.execute('UPDATE waitlist SET status=? WHERE id=? AND shop_id=?',(d['status'],d.get('id'),shop['id']));audit(c,current(request),'Updated cancellation waitlist')
 return redirect(shop_url(request,shop,'waitlist'))
@app.get('/shop/invoice/{ident}')
def owner_invoice(request:Request,ident:str):
 owner_only(request)
 with connect() as c:
  shop=shop_for(request,c);row=c.execute("SELECT * FROM invoices WHERE id=? AND shop_id=? AND status!='draft'",(ident,shop['id'])).fetchone()
 if not row:raise HTTPException(404,'Invoice not found.')
 return Response(mail.invoice_pdf(row),media_type='application/pdf')
@app.get('/book/{slug}')
def public_booking(request:Request,slug:str):
 with connect() as c:
  shop=c.execute('SELECT * FROM shops WHERE slug=? AND active=1',(slug,)).fetchone()
  if not shop:raise HTTPException(404,'This boutique is not currently taking online requests.')
  types=c.execute('SELECT * FROM types WHERE shop_id=? AND active=1 AND public=1 ORDER BY duration DESC',(shop['id'],)).fetchall();type_id=request.query_params.get('type_id',types[0]['id'] if types else '');day=request.query_params.get('date',(today()+timedelta(days=1)).isoformat());times=slots(c,shop,type_id,day);dresses=c.execute('SELECT * FROM dresses WHERE shop_id=? AND active=1 ORDER BY name',(shop['id'],)).fetchall()
 with connect() as c:team=c.execute("SELECT id,name FROM users WHERE shop_id=? AND role IN ('owner','staff') AND active=1 ORDER BY name",(shop['id'],)).fetchall()
 from .profiles import SOURCES
 from .payments import policy,quote,fee
 with connect() as c:rules=policy(c,shop['id'])
 return render(request,'book.html',wait_csrf=request.state.session['csrf'] if current(request) else public_token('/book/'+slug+'/waiting'),rules=rules,fee=fee,quote=quote,team=team,sources=SOURCES,shop=shop,types=types,type_id=type_id,day=day,times=times,dresses=dresses,today=today().isoformat(),maxdate=(today()+timedelta(days=365)).isoformat(),success=False)
@app.post('/book/{slug}')
async def public_submit(request:Request,slug:str):
 d=await form(request)
 with transaction() as c:blocked=limited(c,'book:'+request.client.host,60,3600)
 if blocked:raise HTTPException(429,'Too many requests. Please contact the boutique directly.')
 if d.get('company'):return redirect('/book/'+slug+'/thanks')
 if d.get('privacy')!='on':raise ValueError('Please agree to use your details to arrange this appointment.')
 with transaction() as c:
  shop=c.execute('SELECT * FROM shops WHERE slug=? AND active=1',(slug,)).fetchone()
  if not shop:raise HTTPException(404,'Boutique not found.')
  visit=create_booking(c,shop,d)
  charge=c.execute('SELECT * FROM booking_fees WHERE visit=?',(visit,)).fetchone()
 return booking_receipt(slug,visit,charge)

def booking_receipt(slug,visit,charge):
 path='/book/'+slug+'/thanks'
 if charge and charge['method']!='offline':return redirect(path+'?checkout='+charge['token'])
 proof=public_token('receipt:'+slug+':'+visit)
 return redirect(path+'?visit='+visit+'&proof='+quote(proof))

def receipt_details(c,shop,visit):
 row=c.execute('SELECT a.date,a.time,a.duration,a.guests,a.status,t.name AS visit_type,u.name AS stylist FROM appointments a JOIN types t ON a.type_id=t.id LEFT JOIN users u ON u.id=a.staff_id AND u.shop_id=a.shop_id WHERE a.id=? AND a.shop_id=?',(visit,shop['id'])).fetchone()
 if not row:raise HTTPException(404)
 return {**dict(row),'finish':clock(minute(row['time'])+row['duration'])}

@app.get('/book/{slug}/thanks')
def booking_thanks(request:Request,slug:str):
 with connect() as c:shop=c.execute('SELECT * FROM shops WHERE slug=? AND active=1',(slug,)).fetchone()
 if not shop:raise HTTPException(404,'Boutique not found.')
 token=request.query_params.get('checkout')
 if token:
  with connect() as c:
   charge=c.execute("SELECT * FROM booking_fees WHERE shop_id=? AND token=? AND method!='offline'",(shop['id'],token)).fetchone()
  if not charge:raise HTTPException(404)
  with connect() as c:receipt=receipt_details(c,shop,charge['visit'])
  pending=charge['paid']<charge['amount'] and receipt['status']=='requested'
  return render(request,'book.html',success=True,shop=shop,receipt=receipt,fee_pending=pending,payment_link='/pay/'+charge['token'] if pending else '',due=charge['amount']-charge['paid'])
 visit=request.query_params.get('visit','')
 if visit:
  if not valid_token(request.query_params.get('proof',''),'receipt:'+slug+':'+visit):
   raise ValueError('This receipt has expired. Check your email or sign in to see your visit.')
  with connect() as c:
   receipt=receipt_details(c,shop,visit)
   pending=c.execute('SELECT 1 FROM booking_fees WHERE visit=? AND paid<amount',(visit,)).fetchone()
  return render(request,'book.html',success=True,shop=shop,receipt=receipt,fee_pending=bool(pending and receipt['status']=='requested'))
 return render(request,'book.html',success=True,shop=shop,fee_pending=request.query_params.get('fee')=='1')
@app.get('/bride')
def bride_page(request:Request):
 u=current(request)
 with connect() as c:
  shop=shop_for(request,c);apps=c.execute('SELECT a.*,t.name AS type_name FROM appointments a JOIN types t ON t.id=a.type_id WHERE a.bride_id=? ORDER BY a.date DESC,a.time',(u['id'],)).fetchall();dresses=c.execute('SELECT * FROM dresses WHERE shop_id=? AND active=1',(u['shop_id'],)).fetchall();favourites={r[0] for r in c.execute('SELECT dress_id FROM favourites WHERE user_id=?',(u['id'],))};wait=c.execute("SELECT * FROM waitlist WHERE user_id=? AND status IN ('waiting','contacted')",(u['id'],)).fetchone()
  from .journey import profile,preferences,order_for,gown_info
  prefs=preferences(c,shop['id']);p=profile(c,u['id']);gown_order=order_for(c,shop['id'],u['id'])
  from .payments import policy,fee,quote as fee_quote
  rules=policy(c,shop['id'])
  offers=c.execute("SELECT o.*,a.date,a.time,a.type_id,w.guests,t.name AS type_name FROM waitlist_offers o JOIN waitlist w ON w.id=o.wait_id JOIN appointments a ON a.id=o.source_visit JOIN types t ON t.id=a.type_id WHERE o.shop_id=? AND w.user_id=? AND w.status IN ('waiting','contacted') AND a.status='cancelled' AND o.status='offered' AND o.expires>?",(shop['id'],u['id'],now())).fetchall()
  offers=[{**dict(o),'amount':fee(rules,o['type_id']),'quote':fee_quote(rules,o['type_id']),'terms':rules.get('terms',''),'credit':rules.get('credit')} for o in offers]
  apps=[{**dict(a),'can_change':a['status'] in ('requested','confirmed') and local_visit(a['date'],a['time']).timestamp()-now()>=prefs['change_hours']*3600} for a in apps]
  dresses=[gown_info(d) for d in dresses]
  from .atelier import countdown
  upcoming=sorted((a for a in apps if a['status'] in ('confirmed','requested') and local_visit(a['date'],a['time']).timestamp()>=now()),key=lambda a:(a['date'],a['time']))
  letters=c.execute("SELECT subject,body,created FROM outbox WHERE shop_id=? AND user_id=? AND category='boutique-note' AND status='sent' ORDER BY created DESC LIMIT 20",(shop['id'],u['id'])).fetchall()
  silhouettes=settings(c,'silhouettes:'+shop['id'],{})
  for dress in dresses:dress['silhouette']=silhouettes.get(dress['id'],'')
 return render(request,'bride.html',until=countdown(u['wedding']),upcoming=upcoming,letters=letters,shop=shop,appointments=apps,dresses=dresses,favourites=favourites,wait=wait,profile=p,workflow=prefs,gown_order=gown_order,offers=offers,today=today().isoformat(),notice=request.query_params.get('notice',''))
@app.post('/bride/favourite')
async def favourite(request:Request):
 d=await form(request);u=current(request)
 with transaction() as c:
  dress=c.execute('SELECT * FROM dresses WHERE id=? AND shop_id=? AND active=1',(d.get('id'),u['shop_id'])).fetchone()
  if not dress:raise HTTPException(404,'Dress not found.')
  if c.execute('SELECT 1 FROM favourites WHERE user_id=? AND dress_id=?',(u['id'],dress['id'])).fetchone():c.execute('DELETE FROM favourites WHERE user_id=? AND dress_id=?',(u['id'],dress['id']))
  else:c.execute('INSERT INTO favourites VALUES(?,?)',(u['id'],dress['id']))
  alerts.emit(c,u['shop_id'],'shortlist','bride',u['id'])
 return redirect('/bride#dresses')
@app.post('/bride/cancel')
async def bride_cancel(request:Request):
 d=await form(request);u=current(request)
 with transaction() as c:
  row=c.execute("SELECT * FROM appointments WHERE id=? AND bride_id=? AND status IN ('requested','confirmed')",(d.get('id'),u['id'])).fetchone()
  if not row:raise HTTPException(404,'Active appointment not found.')
  from .journey import editable
  editable(c,u,row['id'])
  from .payments import check_visit
  check_visit(c,row['id'],'cancelled',row['type_id'])
  c.execute("UPDATE appointments SET status='cancelled',updated=?,revision=revision+1 WHERE id=?",(now(),row['id']));c.execute("UPDATE outbox SET status='cancelled' WHERE appointment_id=? AND status='queued'",(row['id'],));s=c.execute('SELECT * FROM shops WHERE id=?',(u['shop_id'],)).fetchone();queue(c,s['email'],'A bride has cancelled a visit',f"A visit on {row['date']} at {row['time']} has been cancelled. Check your shop diary: {BASE}/shop/{s['slug']}",s['id'],appointment=row['id']);audit(c,u,'Bride cancelled appointment '+row['id'])
 return redirect('/bride?notice=Your+appointment+has+been+cancelled')
@app.post('/bride/waitlist')
async def bride_waitlist(request:Request):
 d=await form(request);u=current(request)
 with transaction() as c:
  if not c.execute("SELECT 1 FROM waitlist WHERE user_id=? AND status IN ('waiting','contacted')",(u['id'],)).fetchone():c.execute('INSERT INTO waitlist(id,shop_id,user_id,preferred,notes,created) VALUES(?,?,?,?,?,?)',(uid(),u['shop_id'],u['id'],text(d.get('preferred')),text(d.get('notes'),1000),now()));audit(c,u,'Joined cancellation waitlist')
 return redirect('/bride?notice=You+have+joined+the+cancellation+list')
@app.get('/api/v1/me')
def api_me(request:Request):
 u=current(request);return {k:u[k] for k in ('id','name','email','role','shop_id')}
@app.get('/api/v1/appointments')
def api_appointments(request:Request):
 u=current(request)
 with connect() as c:
  if u['role']=='bride':rows=c.execute('SELECT id,date,time,duration,status,guests,notes FROM appointments WHERE bride_id=? ORDER BY date,time',(u['id'],)).fetchall()
  elif u['role']=='admin':rows=c.execute('SELECT * FROM appointments ORDER BY date,time LIMIT 1000').fetchall()
  else:rows=c.execute('SELECT * FROM appointments WHERE shop_id=? ORDER BY date,time',(u['shop_id'],)).fetchall()
 return [dict(r) for r in rows]
@app.get('/admin/export')
def admin_export(request:Request):
 from .exports import csv_text,bride_rows,visit_rows,wait_rows
 kind=request.query_params.get('kind','')
 queries={'shops':'SELECT * FROM shops','invoices':'SELECT * FROM invoices','audit':'SELECT * FROM audit','staff-time-off':'SELECT * FROM staff_time_off'}
 with connect() as c:
  if kind=='users':headers,rows=bride_rows(c,all_accounts=True)
  elif kind=='brides':headers,rows=bride_rows(c)
  elif kind=='appointments':headers,rows=visit_rows(c)
  elif kind=='waitlist':headers,rows=wait_rows(c)
  elif kind in queries:
   cursor=c.execute(queries[kind]);headers=[col[0] for col in cursor.description];rows=[dict(r) for r in cursor]
  else:raise HTTPException(400,'Choose a supported export.')
 return Response(csv_text(headers,rows),media_type='text/csv',headers={'Content-Disposition':f'attachment; filename="bridebook-{kind}.csv"'})
@app.get('/bride/export')
def bride_export(request:Request):
 u=current(request)
 with connect() as c:
  visits=[dict(r) for r in c.execute('SELECT id,date,time,duration,status,guests,notes FROM appointments WHERE bride_id=?',(u['id'],))];favs=[dict(r) for r in c.execute('SELECT d.name,d.designer FROM favourites f JOIN dresses d ON d.id=f.dress_id WHERE f.user_id=?',(u['id'],))]
 from .profiles import profile
 with connect() as c:preferences=profile(c,u['id'])
 body={'preferences':preferences,'profile':{k:u[k] for k in ('name','email','phone','wedding','created')},'appointments':visits,'favourites':favs}
 return Response(json.dumps(body,indent=2),media_type='application/json',headers={'Content-Disposition':'attachment; filename="my-bridal-details.json"'})

class BodyLimit:
 """Bound request memory even when the sender uses chunked encoding."""
 def __init__(self,app):self.app=app
 async def __call__(self,scope,receive,send):
  if scope['type']!='http' or scope.get('method') not in ('POST','PUT','PATCH'):
   return await self.app(scope,receive,send)
  messages=[];size=0
  while True:
   message=await receive()
   if message['type']=='http.disconnect':return
   size+=len(message.get('body',b''))
   if size>6*1024*1024:
    response=Response('This request is too large. Choose an image smaller than 5 MB.',status_code=413)
    return await response(scope,receive,send)
   messages.append(message)
   if not message.get('more_body'):break
  async def buffered():
   if messages:return messages.pop(0)
   return await receive()
  await self.app(scope,buffered,send)
app.add_middleware(BodyLimit)


@app.get('/shop/{slug}')
def named_shop(request:Request):
 if current(request):return shop_page(request)
 return sign_in_page(request,login_shop=request.state.portal_shop)

@app.post('/shop/{slug}')
async def named_shop_login(request:Request):return await login(request)

@app.get('/shop/{slug}/forgot')
def named_shop_forgot(request:Request):return render(request,'auth.html',mode='forgot',login_shop=request.state.portal_shop)

@app.get('/admin/shops/{slug}')
def admin_named_shop(request:Request):return shop_page(request)

# Keep every workspace action inside the same named portal and authentication scope.
for prefix in ('/shop/{slug}', '/admin/shops/{slug}'):
 for suffix,endpoint in [('settings',shop_settings),('type',type_save),('team',team_save),('closure',closure),('appointment',appointment_add),('appointment-action',appointment_action),('bride',bride_save),('dress',dress_save),('waitlist',waitlist_update)]:
  app.add_api_route(prefix+'/'+suffix,endpoint,methods=['POST'])
 app.add_api_route(prefix+'/invoice/{ident}',owner_invoice,methods=['GET'])
 app.add_api_route(prefix+'/image/{ident}',image_file,methods=['GET'])
for suffix,endpoint,methods in [('logout',logout,['POST']),('account',account_page,['GET']),('account',account_save,['POST']),('forgot',forgot,['POST']),('api/me',api_me,['GET']),('api/appointments',api_appointments,['GET'])]:
 app.add_api_route('/shop/{slug}/'+suffix,endpoint,methods=methods)

from .studio import router as studio_router
app.include_router(studio_router)
from .atelier import router as atelier_router
app.include_router(atelier_router)

@app.post('/admin/reassign')
async def admin_reassign(request:Request):
 d=await form(request)
 if d.get('confirm')!='on':raise ValueError('Confirm the move after choosing the replacement stylist.')
 from .working import reassign
 with transaction() as c:
  source=c.execute("SELECT * FROM users WHERE id=? AND role IN ('owner','staff')",(d.get('source_id'),)).fetchone()
  if not source:raise HTTPException(404,'Team member not found.')
  shop=c.execute('SELECT * FROM shops WHERE id=?',(source['shop_id'],)).fetchone();count=reassign(c,shop,source['id'],d.get('target_id'),current(request))
 return redirect('/admin?tab=accounts&notice='+quote(f'{count} upcoming visits reassigned. Brides have been queued an email.'))

from .journey import router as journey_router
app.include_router(journey_router)

from .branding import router as branding_router
from .onboarding import router as onboarding_router
app.include_router(branding_router)
app.include_router(onboarding_router)
from .stripe_setup import router as stripe_setup_router
app.include_router(stripe_setup_router)

from .trials import router as trial_router
app.include_router(trial_router)

from .collection_import import router as collection_import_router
app.include_router(collection_import_router)

from .readiness import router as readiness_router
app.include_router(readiness_router)
from .advanced import router as advanced_router
app.include_router(advanced_router)
from .guides import router as guide_router
app.include_router(guide_router)
from .payments import router as payment_router
from .checkout import router as checkout_router
app.include_router(payment_router)
app.include_router(checkout_router)
from .inventory import router as inventory_router
app.include_router(inventory_router)
from .orders import router as orders_router
app.include_router(orders_router)

from .pwa import router as pwa_router, installable, installation_setting
app.add_api_route('/admin/installation',installation_setting,methods=['POST'])
app.include_router(pwa_router)

from .boutique_admin import router as boutique_admin_router
app.include_router(boutique_admin_router)
