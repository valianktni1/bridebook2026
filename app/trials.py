"""Self-service, no-card boutique trials and an explicit £20/month continuation enquiry."""
import json,math,re,secrets
from datetime import datetime
from urllib.parse import quote
from fastapi import APIRouter,Request,HTTPException
from . import boutique_rates, main as core, boutique_billing as billing, trial_reminders
from starlette.concurrency import run_in_threadpool
from .store import connect,transaction,settings,put,uid,now,digest,queue,limited,audit,password_hash,BASE
from .booking import email,text,DEFAULT_HOURS,TZ
router=APIRouter()
DAYS=30;MONTHLY=2000;CONTACT='mailto:sales@ivorydigital.uk';SALES='sales@ivorydigital.uk'
def status(c,sid):
 row=c.execute('SELECT * FROM boutique_trials WHERE shop_id=?',(sid,)).fetchone()
 if not row:return None
 r=dict(row)
 r.update(billing.summary(c,r))
 r['heading']=trial_reminders.heading(r['expires'],now())
 r['expired']=r['state']=='paused' or r['state']=='trial' and r['expires']<=now() and not (r['phase']=='scheduled' and now()<r['expires']+7200)
 r['days']=max(0,math.ceil((r['expires']-now())/86400));r['end']=datetime.fromtimestamp(r['expires'],TZ).strftime('%-d %B %Y at %H:%M UK time');return r
def blocked(c,sid):
 t=status(c,sid);return bool(t and t['expired'])
def writable(c,sid):
 if blocked(c,sid):raise HTTPException(403,f"This boutique’s trial has ended. You can still view and export records. Ask Mark about continuing for £{boutique_rates.labels(c,sid)['standard']} a month.")
@router.get('/signup')
def signup_page(request:Request):
 code=request.query_params.get('ivc','')
 return core.render(request,'trial-signup.html',enabled=True,sent=False,
                    campaign_code=code if re.fullmatch('[0-9a-f]{20}',code) else '')
@router.post('/signup')
async def signup(request:Request):
 d=await core.form(request)
 if d.get('company'):raise ValueError('Please contact Mark if you need help creating your boutique.')
 address=email(d.get('email',''));name=text(d.get('name'),100);boutique=text(d.get('boutique'),120)
 if not name or not boutique:raise ValueError('Add your name and your boutique name.')
 if d.get('password')!=d.get('confirm'):raise ValueError('The two passwords must match.')
 if d.get('privacy')!='on':raise ValueError('Please confirm we can use your details to set up and manage this trial.')
 # Persist limiter increments even when a duplicate or invalid password is rejected later.
 with transaction() as c:
  denied=limited(c,'trial-ip:'+request.client.host,10,3600)
  denied=limited(c,'trial-email:'+digest(address),3,86400) or denied
  denied=limited(c,'trial-global',100,86400) or denied
 if denied:raise HTTPException(429,'Please wait before trying signup again, or contact Mark for help.')
 encoded=password_hash(d.get('password',''))
 with transaction() as c:
  if c.execute("SELECT 1 FROM users WHERE email=? AND role IN ('owner','staff','admin')",(address,)).fetchone() or c.execute('SELECT 1 FROM boutique_trials WHERE email=?',(address,)).fetchone():raise ValueError('An account already uses this email. Please sign in or contact Mark rather than starting another trial.')
  sid=uid();owner=uid();stamp=now();stem=re.sub('[^a-z0-9]+','-',boutique.lower()).strip('-')[:32] or 'boutique';slug=stem+'-'+secrets.token_hex(4)
  c.execute('INSERT INTO shops(id,name,slug,email,hours,created) VALUES(?,?,?,?,?,?)',(sid,boutique,slug,address,json.dumps(DEFAULT_HOURS),stamp))
  c.execute("INSERT INTO users(id,email,name,role,shop_id,password,created) VALUES(?,?,?,'owner',?,?,?)",(owner,address,name,sid,encoded,stamp))
  for title,duration,colour in [('Bridal appointment',120,'rose'),('Second appointment',90,'gold'),('Dress fitting',60,'sage')]:c.execute('INSERT INTO types(id,shop_id,name,duration,colour) VALUES(?,?,?,?,?)',(uid(),sid,title,duration,colour))
  c.execute('INSERT INTO boutique_trials(shop_id,email,started,expires,updated) VALUES(?,?,?,?,?)',(sid,address,stamp,stamp+DAYS*86400,stamp))
  # Store the shared campaign code only on successful, opted-in registrations.
  code=d.get('ivc','')
  if d.get('share_source')=='yes' and isinstance(code,str) and re.fullmatch('[0-9a-f]{20}',code):
   audit(c,{'id':owner,'shop_id':sid},'Signup campaign '+code,sid)
  queue(c,address,'Welcome to your own boutique app',f"Hi {name},\n\nYour 30-day trial has started. You can open your boutique here and sign in with the email and password you chose:\n{BASE}/shop/{slug}\n\nYour shop code: {slug}\n\nStart with your website or enter your details, check your hours and appointment lengths, then preview your booking page. You can add stylists and dresses later. Copy your booking link or embed code onto your website during the trial. If you test a real booking, use your own details and cancel it afterwards.\n\nNo card is needed and nothing is charged automatically. If you choose to continue, access is £20 a month. Bespoke additions are quoted separately. Your trial end date is shown in your workspace. Online booking and editing pause after it unless continuation is arranged; existing records remain available to view and export.\n\nI’ll send one friendly check-in when seven days remain. If you did not create this account, reply to let me know.\n\nMark\n{SALES}",sid,owner,category='trial')
  raw=secrets.token_urlsafe(32);c.execute('INSERT INTO sessions VALUES(?,?,?,?)',(digest(raw),owner,secrets.token_urlsafe(32),stamp+7*86400));audit(c,{'id':owner,'shop_id':sid},'Started a 30-day free trial',sid)
 setup_path='/shop/'+slug+'/onboarding'
 response=core.redirect(setup_path)
 response.set_cookie(core.shop_cookie({'id':sid}),raw,max_age=7*86400,httponly=True,secure=core.COOKIE_SECURE,samesite='lax',path='/shop')
 # A short-lived notice for this signup redirect only. Never put the address in a URL.
 response.set_cookie('ib_welcome',digest('welcome:'+digest(raw)),max_age=300,httponly=True,
                     secure=core.COOKIE_SECURE,samesite='lax',path=setup_path)
 return response
def tick(c):
 stamp=now()
 trial_reminders.tick(c,stamp)
 for row in c.execute("SELECT t.*,s.slug,s.name AS boutique,u.id AS owner,u.name FROM boutique_trials t JOIN shops s ON s.id=t.shop_id JOIN users u ON u.shop_id=t.shop_id AND u.email=t.email AND u.role='owner' WHERE t.state='trial' AND t.reminded=0 AND NOT EXISTS (SELECT 1 FROM boutique_checkout b WHERE b.shop=t.shop_id AND b.phase IN ('scheduled','paid','review','attention')) AND t.expires>? AND t.expires<=? AND s.active=1 AND u.active=1",(stamp+trial_reminders.WINDOW,stamp+7*86400)).fetchall():
  # Rechecking at dequeue below prevents stale reminders after an outage/upgrade.
  remaining=max(1,math.ceil((row['expires']-stamp)/86400));end=datetime.fromtimestamp(row['expires'],TZ).strftime('%-d %B %Y')
  prices=boutique_rates.labels(c,row['shop_id'])
  queue(c,row['email'],f'How is your boutique app feeling? {remaining} days left to explore',f"Hi {row['name']},\n\nI hope you’re enjoying having everything together in your boutique app. Your free trial has {remaining} days left, until {end}, so there’s still time to see how it fits into your working day.\n\nStandard is £{prices['standard']} a month. Advanced includes Standard, stock, orders and payment tools for £{prices['advanced']} a month in total. Your diary, bride profiles, favourite gowns and all the little details you’ve added can stay together.\n\nAnd if there’s something you wish it could do for {row['boutique']}, just reply — I’d love to hear your ideas. We can discuss tailoring it further, with any extra development agreed and priced separately before you commit.\n\nThere’s no automatic charge or obligation. If you’d like to continue, let me know here:\n{BASE}/shop/{row['slug']}/trial\n\nYou can also reply to this email. If you decide it’s not for you, that’s absolutely fine. When the trial ends, editing and online booking pause, while your records remain available to view and export.\n\nMark\nIvory Digital\n{SALES}",row['shop_id'],row['owner'],category='trial-checkin')
  c.execute('UPDATE boutique_trials SET reminded=1 WHERE shop_id=?',(row['shop_id'],))
 c.execute("UPDATE outbox SET status='cancelled' WHERE category='trial-checkin' AND status IN ('queued','failed') AND shop_id IN (SELECT shop_id FROM boutique_trials WHERE state!='trial' OR expires<=?)",(stamp+trial_reminders.WINDOW,))
 c.execute("UPDATE outbox SET status='cancelled' WHERE category='trial-checkin' AND status IN ('queued','failed') AND shop_id IN (SELECT id FROM shops WHERE active=0)")
 c.execute("UPDATE outbox SET status='cancelled' WHERE category='trial-checkin' AND status IN ('queued','failed') AND created<?",(stamp-86400,))
@router.get('/shop/{slug}/trial')
def trial_page(request:Request):
 core.owner_only(request)
 with connect() as c:s=core.shop_for(request,c)
 if request.query_params.get('checkout')=='return' and core.current(request)['role']=='owner':
  with transaction() as c:retry=not limited(c,'trial-return:'+s['id'],5,300)
  if retry:billing.refresh(s['id'])
 with transaction() as c:
  trial=status(c,s['id'])
  if trial and core.current(request)['role']=='owner':
   c.execute("UPDATE pwa_inbox SET seen=1 WHERE person=? AND topic='trial' AND ref=?",(core.current(request)['id'],str(trial['expires'])))
 return core.render(request,'trial-account.html',shop=s,trial=trial,tab='trial',notice=request.query_params.get('notice',''))
@router.post('/shop/{slug}/trial')
async def request_continuation(request:Request):
 core.owner_only(request);d=await core.form(request)
 if d.get('action') in ('stripe','switch'):
  if core.current(request)['role']!='owner' or not request.state.shop_portal:
   raise HTTPException(403,'Please sign in as the boutique owner.')
  if d.get('action')=='switch':
   return core.redirect(await run_in_threadpool(billing.switch,request.state.portal_shop,d.get('ref')))
  return core.redirect(await run_in_threadpool(billing.start,request.state.portal_shop,d.get('deadline'),d.get('plan','standard'),d.get('quoted')))
 with transaction() as c:
  s=core.shop_for(request,c);t=status(c,s['id'])
  if not t:raise ValueError('There is no self-service trial on this boutique. Please contact Mark.')
  if t['state']=='active':raise ValueError('Your boutique has already been continued. Contact Mark for changes.')
  if t['arranged']:raise ValueError('This boutique has a Stripe arrangement. Contact Mark for help.')
  if not t['requested']:
   u=core.current(request);note=text(d.get('note'),2000)
   queue(c,SALES,'Boutique trial — continuation requested',f"{u['name']} ({u['email']}) would like to discuss continuing {s['name']} at £{t['prices']['standard']}/month. This is a request only; no payment or activation has occurred.\n\nTheir message:\n{note}\n\nReview: {BASE}/admin?tab=trials",s['id'],u['id'],category='trial')
   c.execute('UPDATE boutique_trials SET requested=1,updated=? WHERE shop_id=?',(now(),s['id']));audit(c,u,f"Requested £{t['prices']['standard']}/month trial continuation",s['id'])
 return core.redirect(core.workspace_root(request,s)+'/trial?notice='+quote('Thanks — your request is with Mark. You have not been charged. He will contact you to arrange continuation.'))
@router.post('/admin/trial/notifications')
async def offer_notifications(request:Request):
 core.require_admin(request)
 d=await core.form(request)
 with transaction() as c:
  sid=d.get('shop_id','')
  if not c.execute("SELECT 1 FROM boutique_trials t JOIN shops s ON s.id=t.shop_id WHERE s.active=1 AND t.shop_id=? AND t.state!='paused'",(sid,)).fetchone():
   raise HTTPException(404,'Active boutique not found.')
  c.execute('INSERT OR IGNORE INTO pwa_gate VALUES(?)',(sid,))
  audit(c,core.current(request),'Made opt-in app notifications available',sid)
 return core.redirect('/admin?tab=trials&notice=App+notifications+available.+The+owner+can+enable+them+on+their+device.')

@router.post('/admin/trial')
async def manage(request:Request):
 core.require_admin(request);d=await core.form(request)
 if d.get('confirm')!='on':raise ValueError('Please confirm this trial change after reviewing the boutique.')
 with transaction() as c:
  t=c.execute('SELECT * FROM boutique_trials WHERE shop_id=?',(d.get('shop_id'),)).fetchone()
  if not t:raise HTTPException(404,'Trial not found.')
  if c.execute('SELECT 1 FROM admin_bin WHERE shop=?',(t['shop_id'],)).fetchone():raise HTTPException(409,'Restore this boutique before changing access.')
  action=d.get('action')
  if action in ('activate','extend') and c.execute("SELECT 1 FROM boutique_checkout WHERE shop=?",(t['shop_id'],)).fetchone():
   raise ValueError('A Stripe checkout or subscription exists. Review it in Stripe before changing the trial.')
  if action=='activate':
   if t['state']=='active':raise ValueError('This shop already has a monthly agreement.')
   c.execute("UPDATE boutique_trials SET state='active',monthly=?,updated=? WHERE shop_id=?",(boutique_rates.amounts(c,t['shop_id'])['standard'],now(),t['shop_id']))
  elif action=='extend':
   if t['state']=='active':raise ValueError('An active boutique does not need a trial extension.')
   days=int(d.get('extension_days',7))
   if days not in (7,14,30):raise ValueError('Choose 7, 14 or 30 days.')
   c.execute("UPDATE boutique_trials SET state='trial',expires=?,updated=? WHERE shop_id=?",(max(now(),t['expires'])+days*86400,now(),t['shop_id']))
  elif action=='pause':c.execute("UPDATE boutique_trials SET state='paused',updated=? WHERE shop_id=?",(now(),t['shop_id']))
  else:raise ValueError('Choose a supported trial action.')
  tick(c);audit(c,core.current(request),'Trial management: '+action,t['shop_id'])
 return core.redirect('/admin?tab=trials&notice=Trial+updated.+No+payment+was+taken.')
