"""Configuration checks and explicit recipient confirmation of a real test email."""
import hashlib,hmac,json,re,secrets
from datetime import timedelta
from urllib.parse import quote
from fastapi import APIRouter,Request,HTTPException
from . import main as core
from .store import connect,transaction,settings,put,now,uid,digest,limited,queue,audit,BASE
from .booking import today,minute
from .working import work_intervals
router=APIRouter()

def mail_fingerprint(c):return hashlib.sha256(json.dumps(settings(c,'smtp',{}),sort_keys=True).encode()).hexdigest()
def form_fingerprint(c,shop):
 values=[dict(shop),[dict(r) for r in c.execute('SELECT id,name,duration,guests,days,public,active FROM types WHERE shop_id=? ORDER BY id',(shop['id'],))],[dict(r) for r in c.execute("SELECT id,active,role FROM users WHERE shop_id=? AND role IN ('owner','staff') ORDER BY id",(shop['id'],))],[dict(r) for r in c.execute('SELECT user_id,hours FROM staff_schedules WHERE shop_id=? ORDER BY user_id',(shop['id'],))]]
 return hashlib.sha256(json.dumps(values,sort_keys=True).encode()).hexdigest()

def summary(c,shop):
 sid=shop['id'];root='/shop/'+shop['slug'];hours=json.loads(shop['hours'])
 types=[dict(r) for r in c.execute('SELECT * FROM types WHERE shop_id=? AND active=1 AND public=1',(sid,))]
 team=[dict(r) for r in c.execute("SELECT * FROM users WHERE shop_id=? AND active=1 AND role IN ('owner','staff')",(sid,))]
 schedules={r['user_id']:json.loads(r['hours']) for r in c.execute('SELECT user_id,hours FROM staff_schedules WHERE shop_id=?',(sid,))}
 coverage=False
 for offset in range(7):
  day=(today()+timedelta(days=offset)).isoformat();weekday=(today()+timedelta(days=offset)).weekday()
  lengths=[t['duration'] for t in types if weekday in json.loads(t['days'])]
  if lengths and any(any(b-a>=min(lengths) for a,b in work_intervals(shop,schedules.get(u['id']),[],day)) for u in team):coverage=True;break
 smtp=settings(c,'smtp',{});configured=bool(smtp.get('enabled') and smtp.get('host') and smtp.get('from_email'))
 proof=settings(c,'email-receipt:'+sid,{})
 confirmed=bool(configured and proof.get('confirmed') and proof.get('recipient')==shop['email'] and proof.get('smtp')==mail_fingerprint(c))
 reviewed=settings(c,'booking-form-reviewed:'+sid,{})
 from .trials import blocked
 owner_active=bool(c.execute("SELECT 1 FROM users WHERE shop_id=? AND role='owner' AND active=1 AND password IS NOT NULL AND password!=''",(sid,)).fetchone())
 checks=[
 {'key':'owner','label':'An owner account is activated','ok':owner_active,'detail':'At least one active owner has chosen a sign-in password.','step':'team'},
 {'key':'contact','label':'Boutique name and contact email','ok':bool(shop['name'] and shop['email']),'detail':'These appear on your booking messages.','step':'details'},
 {'key':'hours','label':'Opening hours and fitting rooms','ok':bool(1<=shop['rooms']<=20 and any(h['open'] and minute(h['from'])<minute(h['to']) for h in hours)),'detail':'At least one open day and a fitting room are needed.','step':'details'},
 {'key':'visits','label':'An appointment type available online','ok':bool(types),'detail':f'{len(types)} appointment types are available online.','step':'visits'},
 {'key':'team','label':'Staff hours cover an appointment','ok':coverage,'detail':'Checks your recurring weekly hours. Holidays, existing visits and date-specific availability still apply.','step':'team'},
 {'key':'email','label':'Test email received and confirmed','ok':confirmed,'detail':'The recipient confirmed the test email arrived.' if confirmed else 'Send a test to your boutique email, then confirm it from the message. SMTP acceptance alone does not complete this check.','step':'workflow'},
 {'key':'form','label':'Booking form checked by the owner','ok':reviewed.get('fingerprint')==form_fingerprint(c,shop),'detail':'Open the form, check the details and available times, then tick the confirmation below. This check resets when your booking configuration changes.','step':'website'},
 {'key':'account','label':'Boutique can accept online requests','ok':bool(shop['active'] and not blocked(c,sid)),'detail':'Your boutique is active and its trial or continued access permits new appointments.','step':'tour'}]
 current=settings(c,'email-receipt:'+sid,{})
 message=c.execute('SELECT status,error FROM outbox WHERE id=? AND shop_id=?',(current.get('message',''),sid)).fetchone()
 return {'checks':checks,'count':sum(v['ok'] for v in checks),'total':len(checks),'ready':all(v['ok'] for v in checks),'email_configured':configured,'email_confirmed':confirmed,'email_status':message['status'] if message else '', 'email_confirmed_at':proof.get('confirmed',0) if confirmed else 0,'book_url':BASE+'/book/'+shop['slug']}

def scope(request):
 core.owner_only(request)
 with connect() as c:return dict(core.shop_for(request,c))

async def page(request:Request):
 shop=scope(request)
 with connect() as c:ready=summary(c,shop)
 return core.render(request,'readiness.html',shop=shop,tab='readiness',launch_readiness=ready,notice=request.query_params.get('notice',''))

async def review(request:Request):
 shop=scope(request);d=await core.form(request)
 if d.get('reviewed')!='on':raise core.FormError('Open and check your booking form, then tick the confirmation.','reviewed')
 with transaction() as c:
  shop=core.shop_for(request,c)
  put(c,'booking-form-reviewed:'+shop['id'],{'fingerprint':form_fingerprint(c,shop),'by':core.current(request)['id'],'at':now()})
  audit(c,core.current(request),'Owner reviewed public booking form',shop['id'])
 return core.redirect(core.workspace_root(request,shop)+'/readiness?notice=Your+booking+form+review+is+saved')

async def send_test(request:Request):
 shop=scope(request);d=await core.form(request)
 with transaction() as c:
  config=settings(c,'smtp',{})
  if not (config.get('enabled') and config.get('host') and config.get('from_email')):raise ValueError('Ask Mark to configure platform email before sending your test.')
  if limited(c,'readiness-email:'+shop['id'],3,3600):raise HTTPException(429,'Please wait an hour before sending another test email.')
  raw=secrets.token_urlsafe(32);token=shop['id']+'.'+raw
  queue(c,shop['email'],'Please confirm your boutique test email',f"Hi,\n\nThis test was requested from {shop['name']} in Ivory Bridal. Please open the link and press Confirm receipt to tell the app this email arrived:\n\n{BASE}/email-check?token={token}\n\nThe link works once and expires in 24 hours. If you did not request this check, you can ignore it. This test does not make an appointment or change your subscription.\n\nMark\nIvory Digital",shop['id'],core.current(request)['id'],category='launch-check')
  message=c.execute('SELECT id FROM outbox WHERE rowid=last_insert_rowid()').fetchone()['id']
  put(c,'email-receipt:'+shop['id'],{'digest':digest(raw),'created':now(),'recipient':shop['email'],'smtp':mail_fingerprint(c),'message':message,'confirmed':0})
  audit(c,core.current(request),'Requested boutique inbox confirmation test',shop['id'])
 if d.get('return_to')=='share':
  return core.redirect(core.workspace_root(request,shop)+'/onboarding?stage=share&notice=Test+email+queued.+Open+it+and+confirm+receipt.')
 return core.redirect(core.workspace_root(request,shop)+'/readiness?notice=Test+email+queued.+Open+it+in+your+inbox+and+confirm+receipt')

def receipt(c,token):
 try:sid,raw=token.split('.',1)
 except ValueError:raise ValueError('This test link is invalid. Ask the boutique owner to send a new one.')
 if not re.fullmatch('[a-f0-9]{32}',sid):raise ValueError('This test link is invalid.')
 proof=settings(c,'email-receipt:'+sid,{})
 shop=c.execute('SELECT * FROM shops WHERE id=?',(sid,)).fetchone()
 if not shop or not proof.get('digest') or now()-proof.get('created',0)>86400 or not hmac.compare_digest(digest(raw),proof['digest']):raise ValueError('This test link has expired or has already been used. Ask the boutique owner to send a new one.')
 if proof.get('recipient')!=shop['email'] or proof.get('smtp')!=mail_fingerprint(c):raise ValueError('Email settings changed after this test was sent. Please request a fresh test.')
 return dict(shop),proof

@router.get('/email-check')
async def receipt_page(request:Request):
 token=request.query_params.get('token','')
 with connect() as c:shop,proof=receipt(c,token)
 return core.render(request,'email-check.html',receipt_shop=shop,receipt_token=token,confirmed=False)

@router.post('/email-check')
async def receipt_confirm(request:Request):
 d=await core.form(request)
 with transaction() as c:
  shop,proof=receipt(c,str(d.get('receipt_token','')))
  sent=c.execute("SELECT 1 FROM outbox WHERE id=? AND shop_id=? AND status='sent'",(proof['message'],shop['id'])).fetchone()
  if not sent:raise ValueError('The email is still being recorded as sent. Please wait a moment and try again.')
  proof['confirmed']=now();proof.pop('digest',None);put(c,'email-receipt:'+shop['id'],proof)
  audit(c,None,'Recipient confirmed boutique test email arrived',shop['id'])
 return core.render(request,'email-check.html',receipt_shop=shop,confirmed=True)

for prefix in ('/shop/{slug}','/admin/shops/{slug}'):
 router.add_api_route(prefix+'/readiness',page,methods=['GET'])
 router.add_api_route(prefix+'/readiness/review',review,methods=['POST'])
 router.add_api_route(prefix+'/readiness/email',send_test,methods=['POST'])
