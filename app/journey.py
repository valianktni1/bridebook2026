"""Scoped bridal self-service, gown fulfilment and daily work queues."""
import json
from datetime import date,datetime,timedelta
from decimal import Decimal,InvalidOperation
from fastapi import APIRouter,Request,HTTPException
from fastapi.responses import JSONResponse
from . import main as core
from .store import connect,transaction,settings,put,now,uid,queue,audit,BASE
from .booking import today,TZ,local_visit,text,slots,edit_booking,create_booking,available
from .profiles import profile,save_profile,checked_dresses
router=APIRouter()
ORDER_STAGES=['Considering','Ordered','Awaiting arrival','Arrived','Fittings','Ready to collect','Collected','Cancelled']
def preferences(c,sid):return {'change_hours':24,'followup_email':False,**settings(c,'workflow:'+sid,{})}
def future_date(value):
 value=text(value,10)
 if value:date.fromisoformat(value)
 return value
def pence(value):
 try:
  n=Decimal(str(value or '0'))
  if not n.is_finite() or n<0 or n>1000000 or n*100!=int(n*100):raise ValueError()
  return int(n*100)
 except (ValueError,InvalidOperation):raise ValueError('Use a positive amount with no more than two decimal places.')
def gown_info(d,day=None):
 d=dict(d);day=day or today().isoformat()
 blocked=bool(d.get('unavailable_from') and d['unavailable_from']<=day<=d['unavailable_until'])
 return {**d,'sample_available':bool(d['active'] and not blocked),'sample_message':('Sample unavailable on this date' if blocked else 'Sample in boutique' if d['active'] else 'Not in the public collection')}
def order_for(c,sid,bid):
 r=c.execute('SELECT * FROM bridal_orders WHERE shop_id=? AND bride_id=?',(sid,bid)).fetchone()
 return dict(r) if r else None
def daily_actions(c,shop,root):
 sid=shop['id'];day=today().isoformat();tomorrow=(today()+timedelta(days=1)).isoformat();actions=[]
 def add(title,detail,url):actions.append({'title':title,'detail':detail,'url':root+url})
 for a in c.execute("SELECT a.*,u.name FROM appointments a JOIN users u ON u.id=a.bride_id WHERE a.shop_id=? AND a.status IN ('requested','confirmed') AND a.date>=? ORDER BY a.date,a.time",(sid,day)):
  if local_visit(a['date'],a['time'])<=datetime.now(TZ):continue
  if a['status']=='requested':add('Review booking request',a['name']+' · '+a['date']+' '+a['time'],'?tab=diary&date='+a['date']+'&visit='+a['id'])
  elif a['date']<=tomorrow and sum(bool(v) for v in json.loads(a['prep']).values())<4:add('Prepare her visit',a['name']+' · '+a['date']+' '+a['time'],'?tab=diary&date='+a['date']+'&visit='+a['id'])
 for b in c.execute("SELECT id,name FROM users WHERE shop_id=? AND role='bride' AND active=1 ORDER BY name",(sid,)):
  p=profile(c,b['id'])
  if p.get('followup_date') and p['followup_date']<=day and not p.get('followup_done'):add('Follow up with her',b['name']+' · due '+p['followup_date'],'?tab=brides&bride='+b['id'])
 for o in c.execute("SELECT o.*,u.name FROM bridal_orders o JOIN users u ON u.id=o.bride_id WHERE o.shop_id=? AND o.stage NOT IN ('Collected','Cancelled') ORDER BY o.expected",(sid,)):
  if o['expected'] and o['expected']<=tomorrow and o['stage'] in ('Ordered','Awaiting arrival'):add('Check gown arrival',o['name']+' · expected '+o['expected'],'?tab=brides&bride='+o['bride_id'])
  if o['balance_due'] and o['balance_due']<=day and o['total']>o['paid']:add('Balance needs attention',o['name']+' · '+core.env.filters['pounds'](o['total']-o['paid']),'?tab=brides&bride='+o['bride_id'])
 failed=c.execute("SELECT count(*) FROM outbox WHERE shop_id=? AND status='failed' AND category NOT IN ('billing','account','trial','trial-checkin','trial-ending','trial-verify','launch-check')",(sid,)).fetchone()[0]
 if failed:add('Check failed emails',str(failed)+' messages need attention','?tab=messages')
 return actions

async def workflow_settings(request:Request):
 core.owner_only(request);d=await core.form(request)
 try:hours=int(d.get('change_hours',24))
 except ValueError:raise ValueError('Choose a valid notice period.')
 if hours not in (0,12,24,48,72):raise ValueError('Choose a valid notice period.')
 with transaction() as c:
  s=core.shop_for(request,c);put(c,'workflow:'+s['id'],{'change_hours':hours,'followup_email':d.get('followup_email')=='on'});audit(c,core.current(request),'Updated bride self-service and follow-up rules',s['id'])
 return core.redirect(core.shop_url(request,s,'settings','Booking and follow-up rules saved'))

async def order_save(request:Request):
 d=await core.form(request)
 with transaction() as c:
  s=core.shop_for(request,c);b=c.execute("SELECT * FROM users WHERE id=? AND shop_id=? AND role='bride'",(d.get('bride_id'),s['id'])).fetchone()
  if not b:raise HTTPException(404,'Bride not found.')
  stage=d.get('stage','Considering')
  if stage not in ORDER_STAGES:raise ValueError('Choose an order stage.')
  gown=d.get('dress_id','');checked_dresses(c,s['id'],[gown] if gown else [])
  total,paid=pence(d.get('total')),pence(d.get('paid'))
  if paid>total:raise ValueError('Payments recorded cannot exceed the order total.')
  old=order_for(c,s['id'],b['id']);revision=int(d.get('revision',0))
  if old and old['revision']!=revision:raise ValueError('Someone else updated this order. Reload before saving.')
  detail=c.execute("SELECT * FROM order_details WHERE bride_id=? AND shop_id=?",(b['id'],s['id'])).fetchone()
  if detail:
   linked=c.execute('SELECT 1 FROM order_stock_lines WHERE shop_id=? AND bride_id=?',(s['id'],b['id'])).fetchone()
   if linked and (total!=old['total'] or (stage=='Cancelled')!=(old['stage']=='Cancelled')):
    raise ValueError('Use Advanced orders to change the price or cancel or reopen an order with stock items.')
   if paid<detail['deposit']:
    raise ValueError('Payments cannot be less than the deposit. Review the order with the owner.')
   if detail['source']=='stock' and (stage!=old['stage'] or gown!=old['dress_id']):
    raise ValueError('The owner can update this stock sale in Advanced orders.')
  from .payments import guard_order
  guard_order(c,s['id'],old,paid,total,stage)
  values={'bride_id':b['id'],'shop_id':s['id'],'dress_id':gown,'stage':stage,'reference':text(d.get('reference')),'size':text(d.get('order_size'),50),'colour':text(d.get('colour'),80),'expected':future_date(d.get('expected')),'fitting':future_date(d.get('fitting')),'collection':future_date(d.get('collection')),'total':total,'paid':paid,'balance_due':future_date(d.get('balance_due')),'notes':text(d.get('order_notes'),2000),'updated':now(),'revision':revision+1}
  c.execute('INSERT INTO bridal_orders('+','.join(values)+') VALUES('+','.join(':'+k for k in values)+') ON CONFLICT(bride_id) DO UPDATE SET '+','.join(k+'=excluded.'+k for k in values if k not in ('bride_id','shop_id')),values)
  audit(c,core.current(request),'Updated gown order and payment record for '+b['id'],s['id'])
 return core.redirect(core.shop_url(request,s,'brides','Gown journey saved')+'&bride='+b['id'])

def editable(c,u,ident):
 a=c.execute("SELECT * FROM appointments WHERE id=? AND bride_id=? AND shop_id=? AND status IN ('requested','confirmed')",(ident,u['id'],u['shop_id'])).fetchone()
 if not a:raise HTTPException(404,'Active appointment not found.')
 s=c.execute('SELECT * FROM shops WHERE id=? AND active=1',(u['shop_id'],)).fetchone()
 if not s:raise HTTPException(404,'Boutique not available.')
 if local_visit(a['date'],a['time']).timestamp()-now()<preferences(c,s['id'])['change_hours']*3600:raise ValueError('This visit is inside the boutique’s notice period. Please contact the team to change it.')
 return a,s

@router.get('/bride/move/{ident}')
def move_page(request:Request,ident:str):
 u=core.current(request)
 with connect() as c:
  a,s=editable(c,u,ident);day=request.query_params.get('date',a['date']);date.fromisoformat(day);times=slots(c,s,a['type_id'],day,'any',a['id'])
 return core.render(request,'bride-move.html',shop=s,visit=a,day=day,times=times,today=today().isoformat())
@router.post('/bride/move/{ident}')
async def move_visit(request:Request,ident:str):
 d=await core.form(request);u=core.current(request)
 with transaction() as c:
  a,s=editable(c,u,ident)
  # Only the date, time and guests are customer editable. Never accept staff notes, status, room or bride IDs.
  edit_booking(c,s,a,{'date':d.get('date',''),'time':d.get('time',''),'staff_id':'any','room':'any','guests':d.get('guests',a['guests'])},u)
 return core.redirect('/bride?notice=Your+visit+has+been+updated')
@router.post('/bride/attending')
async def attending(request:Request):
 d=await core.form(request);u=core.current(request)
 with transaction() as c:
  a=c.execute("SELECT * FROM appointments WHERE id=? AND bride_id=? AND shop_id=? AND status='confirmed'",(d.get('id'),u['id'],u['shop_id'])).fetchone()
  if not a or local_visit(a['date'],a['time']).timestamp()<=now():raise ValueError('Choose an upcoming confirmed appointment.')
  c.execute('UPDATE appointments SET attendance_confirmed=? WHERE id=?',(now(),a['id']));audit(c,u,'Bride confirmed attendance',u['shop_id'])
 return core.redirect('/bride?notice=Thank+you.+Your+stylist+knows+you+are+coming')
@router.post('/bride/profile')
async def bride_profile(request:Request):
 d=await core.form(request);u=core.current(request)
 with transaction() as c:
  if 'phone' in d:
   phone=text(d['phone'],50)
   if phone and len(phone)<5:raise ValueError('Check your phone number.')
   if phone:c.execute("UPDATE users SET phone=? WHERE id=?",(phone,u['id']))
  wedding=future_date(d.get('wedding'));c.execute('UPDATE users SET wedding=? WHERE id=?',(wedding,u['id']))
  save_profile(c,u['id'],u['shop_id'],{k:d[k] for k in ('budget','size','style','comfort','contact_method','source') if k in d});audit(c,u,'Updated own bridal preferences',u['shop_id'])
 return core.redirect('/bride?notice=Your+preferences+have+been+saved#preferences')

async def followup_action(request:Request):
 d=await core.form(request)
 with transaction() as c:
  s=core.shop_for(request,c);b=c.execute("SELECT * FROM users WHERE id=? AND shop_id=? AND role='bride'",(d.get('bride_id'),s['id'])).fetchone()
  if not b:raise HTTPException(404,'Bride not found.')
  values={'followup_date':future_date(d.get('followup_date')),'followup_done':'on' if d.get('followup_done')=='on' else 'off','followup_note':text(d.get('followup_note'),500)};save_profile(c,b['id'],s['id'],values);audit(c,core.current(request),'Updated bride follow-up task',s['id'])
 return core.redirect(core.shop_url(request,s,'brides','Follow-up saved')+'&bride='+b['id'])

def workflow_tick(c):
 # Expired invitations stay auditable. Never claim to reserve a public diary slot.
 c.execute("UPDATE waitlist_offers SET status='expired' WHERE status='offered' AND expires<=?",(now(),))
 for o in c.execute("SELECT id FROM waitlist_offers WHERE status!='offered'"):
  c.execute("UPDATE outbox SET status='cancelled' WHERE category=? AND status IN ('queued','failed')",('wait-offer:'+o['id'],))
 for b in c.execute("SELECT u.*,s.name AS shop_name FROM users u JOIN shops s ON s.id=u.shop_id WHERE u.role='bride' AND u.active=1 AND s.active=1"):
  from .trials import blocked
  if blocked(c,b['shop_id']):continue
  p=profile(c,b['id']);day=p.get('followup_date')
  if not preferences(c,b['shop_id'])['followup_email'] or not day or day>today().isoformat() or p.get('followup_done'):continue
  key='followup:'+b['id']+':'+day
  if settings(c,key,False):continue
  queue(c,b['email'],'A little follow-up from '+b['shop_name'],f"Hello {b['name']},\n\nWe hope you enjoyed your visit. If you would like another look at your favourites or have any questions about your appointment, please get in touch with your boutique.\n\nYour private area: {BASE}/login",b['shop_id'],b['id'],category='followup');put(c,key,True)

async def offer_slot(request:Request):
 d=await core.form(request)
 with transaction() as c:
  s=core.shop_for(request,c);w=c.execute("SELECT w.*,u.email,u.active FROM waitlist w JOIN users u ON u.id=w.user_id WHERE w.id=? AND w.shop_id=? AND w.status IN ('waiting','contacted')",(d.get('wait_id'),s['id'])).fetchone()
  if not w or not w['active']:raise HTTPException(404,'Waiting bride not found.')
  a=c.execute("SELECT * FROM appointments WHERE id=? AND shop_id=? AND status='cancelled'",(d.get('visit_id'),s['id'])).fetchone()
  if not a:raise ValueError('Choose a cancelled visit from this boutique.')
  if w['type_id'] and w['type_id']!=a['type_id'] or w['from_date'] and w['from_date']>a['date'] or w['to_date'] and w['to_date']<a['date']:raise ValueError('This visit is outside her requested dates or visit type.')
  from .booking import guest_limit
  t=c.execute('SELECT * FROM types WHERE id=?',(a['type_id'],)).fetchone()
  if w['guests']>guest_limit(t,a['date']) or not available(c,s,a['type_id'],a['date'],a['time']):raise ValueError('This space is no longer suitable or available.')
  if c.execute("SELECT 1 FROM waitlist_offers WHERE wait_id=? AND source_visit=? AND status='offered' AND expires>?",(w['id'],a['id'],now())).fetchone():raise ValueError('An invitation is already open for this bride and space.')
  ident=uid();expires=min(now()+7200,int(local_visit(a['date'],a['time']).timestamp()))
  c.execute("INSERT INTO waitlist_offers VALUES(?,?,?,?,?,?,'offered')",(ident,s['id'],w['id'],a['id'],now(),expires))
  queue(c,w['email'],'A bridal appointment space has opened',f"A visit on {a['date']} at {a['time']} may suit you. Sign in to your private area to request it within two hours: {BASE}/bride\n\nThe invitation expires and availability can change; the space is reserved only when your request succeeds. Please contact the boutique if you need help.",s['id'],w['user_id'],category='wait-offer:'+ident);audit(c,core.current(request),'Sent expiring cancellation invitation',s['id'])
 return core.redirect(core.shop_url(request,s,'waitlist','Two-hour invitation queued. The slot remains subject to availability.'))
@router.post('/bride/accept-offer')
async def accept_offer(request:Request):
 d=await core.form(request);u=core.current(request)
 with transaction() as c:
  o=c.execute("SELECT o.*,w.user_id,w.guests,w.id AS wait_id FROM waitlist_offers o JOIN waitlist w ON w.id=o.wait_id WHERE o.id=? AND o.shop_id=? AND w.user_id=? AND w.status IN ('waiting','contacted') AND o.status='offered' AND o.expires>?",(d.get('id'),u['shop_id'],u['id'],now())).fetchone()
  if not o:raise ValueError('This invitation has expired or is no longer available.')
  a=c.execute('SELECT * FROM appointments WHERE id=? AND shop_id=?',(o['source_visit'],u['shop_id'])).fetchone();s=c.execute('SELECT * FROM shops WHERE id=?',(u['shop_id'],)).fetchone()
  if not a or a['shop_id']!=s['id'] or a['status']!='cancelled' or not s['active']:
   raise ValueError('This invitation is no longer available.')
  key='quote_'+a['type_id']
  from .payments import policy,quote as fee_quote
  if d.get(key,'')!=fee_quote(policy(c,s['id']),a['type_id']):
   raise ValueError('The fee has changed. Reopen My visits to check the latest terms before accepting.')
  ident=create_booking(c,s,{'type_id':a['type_id'],'date':a['date'],'time':a['time'],'guests':o['guests'],
                            key:d.get(key,''),'accept_fee':d.get('accept_fee','')},bride=u)
  charge=c.execute('SELECT * FROM booking_fees WHERE visit=?',(ident,)).fetchone()
  c.execute("UPDATE waitlist_offers SET status='accepted' WHERE id=?",(o['id'],));c.execute("UPDATE waitlist SET status='booked' WHERE id=?",(o['wait_id'],))
 if charge:return core.booking_receipt(s['slug'],ident,charge)
 return core.redirect('/bride?notice=Your+appointment+request+is+in+the+diary')
for prefix in ('/shop/{slug}','/admin/shops/{slug}'):
 for path,handler in [('workflow',workflow_settings),('gown-order',order_save),('followup',followup_action),('offer-slot',offer_slot)]:router.add_api_route(prefix+'/'+path,handler,methods=['POST'])
