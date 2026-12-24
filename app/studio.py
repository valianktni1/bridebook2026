import json,re,io,csv
from datetime import date,datetime,timedelta,timezone
from fastapi import APIRouter,Request,HTTPException
from fastapi.responses import Response,JSONResponse
from . import main as core
from .store import *
from .booking import *
from .profiles import *
from .planner import planning,STATUS
router=APIRouter()
def money(value):return f'£{value/100:,.2f}'
def own_visit(c,shop,ident):
 row=c.execute('''SELECT a.*,b.name AS bride_name,b.email,b.phone,b.wedding,b.notes AS bride_private_notes,t.name AS type_name,t.colour,u.name AS stylist FROM appointments a JOIN users b ON b.id=a.bride_id JOIN users u ON u.id=a.staff_id JOIN types t ON t.id=a.type_id WHERE a.id=? AND a.shop_id=?''',(ident,shop['id'])).fetchone()
 if not row:raise HTTPException(404,'Appointment not found.')
 return {**dict(row),'updates_for_team':visit_updates(c,ident),
         'started':local_visit(row['date'],row['time'])<=datetime.now(TZ),
         'correctable':bool(c.execute('SELECT 1 FROM attendance_history WHERE appointment_id=?',(ident,)).fetchone())}
def workspace(request):
 with connect() as c:
  shop=dict(core.shop_for(request,c));sid=shop['id'];tab=request.query_params.get('tab','overview');selected=request.query_params.get('date',today().isoformat());date.fromisoformat(selected)
  if tab not in ('overview','diary','brides','dresses','waitlist','messages','settings','website','invoices'):raise ValueError('Choose a workspace section from the menu.')
  view=request.query_params.get('view','day')
  if view not in ('week','day','agenda'):view='day'
  staff=request.query_params.get('staff','all');status=request.query_params.get('status','all');room=request.query_params.get('room','all');kind=request.query_params.get('type','all');q=text(request.query_params.get('q'),100)
  if status not in ('all',*STATUS):status='all'
  team=[dict(r) for r in c.execute("SELECT * FROM users WHERE shop_id=? AND role IN ('owner','staff') ORDER BY active DESC,name",(sid,))]
  schedules={r['user_id']:json.loads(r['hours']) for r in c.execute('SELECT * FROM staff_schedules WHERE shop_id=?',(sid,))}
  time_off=[dict(r) for r in c.execute('SELECT o.*,u.name FROM staff_time_off o JOIN users u ON u.id=o.user_id WHERE o.shop_id=? AND o.to_date>=? ORDER BY o.from_date,o.from_time',(sid,today().isoformat()))]
  for member in team:
   member['working']=schedules.get(member['id'],json.loads(shop['hours']));member['inherits_hours']=member['id'] not in schedules
   member['time_off']=[o for o in time_off if o['user_id']==member['id']]
  types=[dict(r) for r in c.execute('SELECT * FROM types WHERE shop_id=? ORDER BY name',(sid,))]
  from .journey import daily_actions,preferences,order_for,ORDER_STAGES,gown_info
  dresses=[gown_info(r,selected) for r in c.execute('SELECT * FROM dresses WHERE shop_id=? ORDER BY active DESC,name',(sid,))]
  workflow=preferences(c,sid);actions=daily_actions(c,shop,core.workspace_root(request,shop))
  brides=[dict(r) for r in c.execute("SELECT * FROM users WHERE shop_id=? AND role='bride' ORDER BY name",(sid,))]
  profiles={b['id']:profile(c,b['id']) for b in brides}
  for b in brides:b['profile']=profiles[b['id']]
  appointments=[dict(r) for r in c.execute('''SELECT a.*,b.name AS bride_name,b.email,b.phone,b.wedding,t.name AS type_name,t.colour,u.name AS stylist FROM appointments a JOIN users b ON b.id=a.bride_id JOIN users u ON u.id=a.staff_id JOIN types t ON t.id=a.type_id WHERE a.shop_id=? ORDER BY a.date,a.time,a.id''',(sid,))]
  for a in appointments:a['profile']=profiles.get(a['bride_id'],{});a['prep_done']=sum(bool(v) for v in json.loads(a['prep']).values())
  waitlist=[dict(r) for r in c.execute('SELECT w.*,u.name,u.email,u.phone,u.wedding,t.name AS type_name FROM waitlist w JOIN users u ON u.id=w.user_id LEFT JOIN types t ON t.id=w.type_id WHERE w.shop_id=? ORDER BY w.created DESC',(sid,))]
  closures=[dict(r) for r in c.execute('SELECT * FROM closures WHERE shop_id=? ORDER BY date',(sid,))];shop['closures']=closures
  all_dates=request.query_params.get('scope')=='all' and view=='agenda' and tab=='diary'
  plan=planning(shop,appointments,team,selected,view,staff,status,room,kind,q,all_dates)
  matches=[b for b in brides if q.casefold() in ' '.join((b['name'],b['email'],b['phone'] or '')).casefold()] if q else []
  from urllib.parse import urlencode
  filters={'staff':staff,'status':status,'room':room,'type':kind}
  if q:filters['q']=q
  if all_dates:filters['scope']='all'
  diary_filters=urlencode({k:v for k,v in filters.items() if v!='all' or k in ('scope','q')})
  if diary_filters:diary_filters='&'+diary_filters
  readiness=None
  if tab=='overview' and core.current(request)['role'] in ('owner','admin'):
   from .readiness import summary
   readiness=summary(c,c.execute('SELECT * FROM shops WHERE id=?',(sid,)).fetchone())
  favourites=[dict(r) for r in c.execute('SELECT f.user_id,d.* FROM favourites f JOIN dresses d ON d.id=f.dress_id WHERE d.shop_id=?',(sid,))]
  visit=None;visit_dresses=[];wait_matches=[]
  if request.query_params.get('visit'):
   visit=own_visit(c,shop,request.query_params['visit']);visit['profile']=profile(c,visit['bride_id']);visit['prep_data']=json.loads(visit['prep'])
   visit_dresses=[dict(r) for r in c.execute('SELECT d.* FROM dresses d WHERE d.shop_id=? AND (d.id IN (SELECT dress_id FROM visit_favourites WHERE appointment_id=?) OR d.id IN (SELECT dress_id FROM favourites WHERE user_id=?))',(sid,visit['id'],visit['bride_id']))]
   wait_matches=[w for w in waitlist if w['status']=='waiting' and (not w['type_id'] or w['type_id']==visit['type_id']) and (not w['from_date'] or w['from_date']<=visit['date']) and (not w['to_date'] or w['to_date']>=visit['date'])]
  bride_detail=None
  if request.query_params.get('bride'):
   bride_detail=next((b for b in brides if b['id']==request.query_params['bride']),None)
   if not bride_detail:raise HTTPException(404,'Bride not found.')
  invoices=[dict(r) for r in c.execute('SELECT * FROM invoices WHERE shop_id=? ORDER BY created DESC',(sid,))] if core.current(request)['role'] in ('admin','owner') else []
  messages=[dict(r) for r in c.execute("SELECT * FROM outbox WHERE shop_id=? AND category NOT IN ('account','billing','trial','trial-checkin','trial-ending','trial-verify','launch-check') ORDER BY created DESC LIMIT 300",(sid,))]
  for m in messages:m['body']=re.sub(r'https?://\S+/activate\?token=[A-Za-z0-9_-]+','[Private account link sent to the recipient]',m['body'])
  activity=c.execute('SELECT * FROM audit WHERE shop_id=? ORDER BY id DESC LIMIT 8',(sid,)).fetchall()
  stats={'today':sum(a['date']==selected and a['status']!='cancelled' for a in appointments),'pending':sum(a['status']=='requested' for a in appointments),'waiting':sum(w['status']=='waiting' for w in waitlist),'yes':sum(b['profile']['journey']=='Found her dress' for b in brides)}
  today_apps=[a for a in appointments if a['date']==selected and a['status'] not in ('cancelled','no-show')]
  now_local = datetime.now(TZ)
  next_visit = next((a for a in appointments if a['status']=='confirmed' and local_visit(a['date'],a['time'])>now_local), None)
  requests = [a for a in appointments if a['status']=='requested']
  week_counts={d.isoformat():sum(a['date']==d.isoformat() and a['status']!='cancelled' for a in appointments) for d in plan['days']}
  chosen=None
  if request.query_params.get('edit'):
   chosen=own_visit(c,shop,request.query_params['edit'])
   if chosen['status'] not in ('requested','confirmed'):raise ValueError('This visit is completed or cancelled. Add a new visit instead.')
  if chosen and not visit:
   visit_dresses=[dict(r) for r in c.execute('SELECT d.* FROM dresses d WHERE d.shop_id=? AND (d.id IN (SELECT dress_id FROM visit_favourites WHERE appointment_id=?) OR d.id IN (SELECT dress_id FROM favourites WHERE user_id=?))',(sid,chosen['id'],chosen['bride_id']))]
  prefill={'date':selected,'time':request.query_params.get('time',''),'bride_id':request.query_params.get('for_bride',''),'wait_id':request.query_params.get('wait','')}
  if prefill['wait_id']:
   w=next((w for w in waitlist if w['id']==prefill['wait_id'] and w['user_id']==prefill['bride_id']),None)
   if not w:raise HTTPException(404,'Waitlist entry not found.')
   prefill.update(type_id=w['type_id'],guests=w['guests'])
  if prefill['bride_id'] and not any(b['id']==prefill['bride_id'] for b in brides):raise HTTPException(404,'Bride not found.')
  smtp_ready=bool(settings(c,'smtp',{}).get('enabled'))
  gown_order=order_for(c,sid,bride_detail['id']) if bride_detail else None
  from .atelier import studio_data
  extras=studio_data(c,shop,core.current(request)['role'],tab,selected,team,today_apps,appointments,brides,dresses,favourites,bride_detail,{r['date'] for r in closures})
 return core.render(request,'studio.html',**extras,requests=requests,tomorrow=(today()+timedelta(days=1)).isoformat(),matches=matches,all_dates=all_dates,diary_filters=diary_filters,readiness=readiness,workflow=workflow,actions=actions,gown_order=gown_order,order_stages=ORDER_STAGES,shop=shop,tab=tab,selected=selected,view=plan['view'],plan=plan,appointments=appointments,brides=brides,bride_detail=bride_detail,team=team,types=types,dresses=dresses,favourites=favourites,waitlist=waitlist,closures=closures,hours=json.loads(shop['hours']),invoices=invoices,messages=messages,activity=activity,stats=stats,today_apps=today_apps,next_visit=next_visit,week_counts=week_counts,visit=visit,visit_dresses=visit_dresses,wait_matches=wait_matches,editing=chosen,prefill=prefill,statuses=STATUS,sources=SOURCES,journeys=JOURNEYS,prep_labels=PREP,staff_filter=staff,status_filter=status,room_filter=room,type_filter=kind,q=q,today=today().isoformat(),maxdate=(today()+timedelta(days=365)).isoformat(),smtp_ready=smtp_ready,notice=request.query_params.get('notice',''))

async def profile_save(request:Request):
 d=await core.form(request)
 with transaction() as c:
  shop=core.shop_for(request,c);ident=d.get('id')
  if not ident:ident=create_bride(c,shop,d,core.current(request))
  else:
   b=c.execute("SELECT * FROM users WHERE id=? AND shop_id=? AND role='bride'",(ident,shop['id'])).fetchone()
   if not b:raise HTTPException(404,'Bride not found.')
   name=text(d.get('name'));address=email(d.get('email',''));phone=text(d.get('phone'),50);wedding=text(d.get('wedding'),10)
   if not name or len(phone)<5:raise ValueError('Add a name and a valid contact telephone number.')
   if wedding:date.fromisoformat(wedding)
   c.execute('UPDATE users SET name=?,email=?,phone=?,wedding=?,notes=? WHERE id=?',(name,address,phone,wedding,text(d.get('private_notes'),5000),ident));save_profile(c,ident,shop['id'],d)
   if address!=b['email']:c.execute('DELETE FROM sessions WHERE user_id=?',(ident,));c.execute('DELETE FROM tokens WHERE user_id=?',(ident,))
   audit(c,core.current(request),'Updated bride profile '+ident,shop['id'])
  if 'favourites_present' in d:replace_favourites(c,ident,shop['id'],d.get('dress_ids',[]))
 return core.redirect(core.shop_url(request,shop,'brides','Bride profile saved'))

async def appointment_edit(request:Request):
 d=await core.form(request)
 with transaction() as c:shop=core.shop_for(request,c);row=own_visit(c,shop,d.get('id'));edit_booking(c,shop,row,d,core.current(request))
 return core.redirect(core.shop_url(request,shop,'diary','Appointment updated'))
async def preparation_save(request:Request):
 d=await core.form(request)
 with transaction() as c:
  shop=core.shop_for(request,c);row=own_visit(c,shop,d.get('id'));prep={k:d.get(k)=='on' for k in PREP}
  c.execute('UPDATE appointments SET prep=?,staff_notes=?,updated=? WHERE id=?',(json.dumps(prep),text(d.get('staff_notes'),5000),now(),row['id']));audit(c,core.current(request),'Updated visit preparation '+row['id'],shop['id'])
 return core.redirect(core.shop_url(request,shop,'diary','Visit preparation saved')+'&visit='+row['id'])
async def waitlist_add(request:Request):
 d=await core.form(request)
 with transaction() as c:
  shop=core.shop_for(request,c);b=c.execute("SELECT * FROM users WHERE id=? AND shop_id=? AND role='bride' AND active=1",(d.get('bride_id'),shop['id'])).fetchone()
  if not b:
   if d.get('bride_id'):raise ValueError('Choose a bride from this boutique.')
   ident=create_bride(c,shop,d,core.current(request));b=c.execute('SELECT * FROM users WHERE id=?',(ident,)).fetchone()
  type_id=d.get('type_id') or None
  if type_id and not c.execute('SELECT 1 FROM types WHERE id=? AND shop_id=?',(type_id,shop['id'])).fetchone():raise ValueError('Choose a visit type from this boutique.')
  first=d.get('from_date') or today().isoformat();last=d.get('to_date') or (today()+timedelta(days=30)).isoformat()
  if date.fromisoformat(last)<date.fromisoformat(first):raise ValueError('The last available date must be on or after the first.')
  guests=int(d.get('guests',0))
  if not 0<=guests<=20:raise ValueError('Choose 0–20 guests.')
  c.execute('INSERT INTO waitlist(id,shop_id,user_id,preferred,notes,status,created,type_id,from_date,to_date,guests) VALUES(?,?,?,?,?,\'waiting\',?,?,?,?,?)',(uid(),shop['id'],b['id'],text(d.get('preferred')),text(d.get('notes'),1000),now(),type_id,first,last,guests));audit(c,core.current(request),'Added bride to cancellation list',shop['id'])
 return core.redirect(core.shop_url(request,shop,'waitlist','Bride added to the cancellation list'))
async def waitlist_invite(request:Request):
 d=await core.form(request)
 with transaction() as c:
  shop=core.shop_for(request,c);row=c.execute('SELECT w.*,u.email FROM waitlist w JOIN users u ON u.id=w.user_id WHERE w.id=? AND w.shop_id=? AND u.active=1',(d.get('id'),shop['id'])).fetchone()
  if not row:raise HTTPException(404,'Waitlist entry not found.')
  queue(c,row['email'],'A little space in the diary',f"A space may now be available at {shop['name']}. Have a look at the current times: {BASE}/book/{shop['slug']}\n\nAvailability is shared and the slot is not reserved until requested. You can also contact {shop['email']}.",shop['id'],row['user_id']);c.execute("UPDATE waitlist SET status='contacted' WHERE id=?",(row['id'],));audit(c,core.current(request),'Invited waitlist bride to check availability',shop['id'])
 return core.redirect(core.shop_url(request,shop,'waitlist','Availability invitation queued'))
async def compose(request:Request):
 d=await core.form(request);subject=text(d.get('subject'),180);body=text(d.get('body'),12000)
 if not subject or not body:raise ValueError('Add a subject and a message.')
 with transaction() as c:
  shop=core.shop_for(request,c);b=c.execute("SELECT * FROM users WHERE id=? AND shop_id=? AND role='bride' AND active=1",(d.get('bride_id'),shop['id'])).fetchone()
  if not b:raise ValueError('Choose a bride from this boutique.')
  queue(c,b['email'],subject,body,shop['id'],b['id'],category='boutique-note');audit(c,core.current(request),'Queued message to bride '+b['id'],shop['id'])
 return core.redirect(core.shop_url(request,shop,'messages','Message queued for email delivery'))
async def message_action(request:Request):
 d=await core.form(request)
 with transaction() as c:
  shop=core.shop_for(request,c);m=c.execute("SELECT * FROM outbox WHERE id=? AND shop_id=? AND category NOT IN ('account','billing','trial','trial-checkin','trial-ending','trial-verify','launch-check')",(d.get('id'),shop['id'])).fetchone()
  if not m:raise HTTPException(404,'Message not found.')
  if d.get('action')=='retry' and m['status']=='failed':c.execute("UPDATE outbox SET status='queued',attempts=0,error='',next_attempt=? WHERE id=?",(now(),m['id']))
  elif d.get('action')=='cancel' and m['status'] in ('queued','failed'):c.execute("UPDATE outbox SET status='cancelled' WHERE id=?",(m['id'],))
  else:raise ValueError('That message cannot be changed in its current state.')
  audit(c,core.current(request),'Changed shop email queue '+m['id'],shop['id'])
 return core.redirect(core.shop_url(request,shop,'messages','Email queue updated'))

def availability(request:Request):
 with connect() as c:
  shop=core.shop_for(request,c);ident=request.query_params.get('exclude','')
  if ident:own_visit(c,shop,ident)
  type_id=request.query_params.get('type_id','');day=request.query_params.get('date','');staff=request.query_params.get('staff_id','any');t=c.execute('SELECT * FROM types WHERE id=? AND shop_id=?',(type_id,shop['id'])).fetchone()
  try:
   times=slots(c,shop,type_id,day,staff,ident)
   requested_room=request.query_params.get('room','any')
   if requested_room!='any':times=[time for time in times if any(room==int(requested_room) for _,room in available(c,shop,type_id,day,time,staff,ident))]
   limit=guest_limit(t,day) if t else 0
  except ValueError:times=[];limit=0
 return {'times':times,'maxGuests':limit}

def public_availability(request:Request,slug:str):
 with connect() as c:
  shop=c.execute('SELECT * FROM shops WHERE slug=? AND active=1',(slug,)).fetchone()
  if not shop:raise HTTPException(404,'Boutique not found.')
  type_id=request.query_params.get('type_id','');t=c.execute('SELECT * FROM types WHERE id=? AND shop_id=? AND active=1 AND public=1',(type_id,shop['id'])).fetchone();day=request.query_params.get('date','')
  if not t:return {'times':[],'maxGuests':0}
  if request.query_params.get('week')=='1':
   start=date.fromisoformat(day)
   if not today()<=start<=today()+timedelta(days=365):raise ValueError('Choose dates in the next year.')
   staff=request.query_params.get('staff_id') or 'any'
   days=[]
   for n in range(7):
    d=start+timedelta(days=n)
    if d>today()+timedelta(days=365):break
    h=json.loads(shop['hours'])[d.weekday()]
    free=h['open'] and any(available(c,shop,type_id,d.isoformat(),clock(i),staff)
         for i in range(((minute(h['from'])+14)//15)*15,minute(h['to'])-t['duration']+1,15))
    days.append(dict(day=d.isoformat(),free=free,limit=guest_limit(t,d.isoformat())))
   return {'days':days}
  if request.query_params.get('next')=='1':
   start=max(today(),date.fromisoformat(day)+timedelta(days=1))
   staff=request.query_params.get('staff_id') or 'any'
   results=[]
   # Bound a single search to a fortnight. Stop at the first free time on each day.
   for offset in range(14):
    candidate=start+timedelta(days=offset)
    if candidate>today()+timedelta(days=365):break
    hours=json.loads(shop['hours'])[candidate.weekday()]
    if not hours['open']:continue
    day_key=candidate.isoformat()
    for i in range(((minute(hours['from'])+14)//15)*15,minute(hours['to'])-t['duration']+1,15):
     if available(c,shop,type_id,day_key,clock(i),staff):
      results.append({'date':day_key,'time':clock(i),'limit':guest_limit(t,day_key)})
      break
    if len(results)==3:break
   return {'dates':results,'through':min(start+timedelta(days=13),today()+timedelta(days=365)).isoformat()}
  try:times=slots(c,shop,type_id,day,request.query_params.get('staff_id','any'));limit=guest_limit(t,day)
  except ValueError:times=[];limit=0
 return {'times':times,'maxGuests':limit}

def visit_brief(request:Request,ident:str):
 with connect() as c:
  shop=core.shop_for(request,c);visit=own_visit(c,shop,ident);p=profile(c,visit['bride_id']);dresses=c.execute('SELECT name FROM dresses WHERE shop_id=? AND (id IN (SELECT dress_id FROM favourites WHERE user_id=?) OR id IN (SELECT dress_id FROM visit_favourites WHERE appointment_id=?))',(shop['id'],visit['bride_id'],ident)).fetchall()
 return core.render(request,'brief.html',shop=shop,visit=visit,profile=p,dresses=dresses,prep_labels=PREP,prep=json.loads(visit['prep']),statuses=STATUS)

def calendar_file(request:Request,ident:str):
 with connect() as c:shop=core.shop_for(request,c);a=own_visit(c,shop,ident)
 return calendar_response(shop,a)

def calendar_response(shop,a):
 def esc(v):return str(v).replace('\\','\\\\').replace('\r','').replace('\n','\\n').replace(',','\\,').replace(';','\\;')
 def utc(d):return d.astimezone(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
 start=local_visit(a['date'],a['time']);end=start+timedelta(minutes=a['duration'])
 lines=['BEGIN:VCALENDAR','VERSION:2.0','PRODID:-//Ivory Digital//Bridal Appointments//EN','BEGIN:VEVENT','UID:'+a['id']+'@ivorydigital.uk','SEQUENCE:'+str(a['revision']),'DTSTAMP:'+utc(datetime.now(TZ)),'DTSTART:'+utc(start),'DTEND:'+utc(end),'SUMMARY:'+esc(a['type_name']+' · '+a['bride_name']),'LOCATION:'+esc(shop['address']),'DESCRIPTION:'+esc('Stylist: '+a['stylist']+' · Room '+str(a['room'])+' · '+STATUS[a['status']]),'STATUS:'+('CANCELLED' if a['status']=='cancelled' else 'CONFIRMED' if a['status'] in ('confirmed','attended') else 'TENTATIVE'),'END:VEVENT','END:VCALENDAR','']
 # Fold by UTF-8 bytes for calendar clients, without splitting a code point.
 folded=[]
 for line in lines:
  chunk='';size=0
  for ch in line:
   if size+len(ch.encode())>73:folded.append(chunk);chunk=' ';size=1
   chunk+=ch;size+=len(ch.encode())
  folded.append(chunk)
 return Response('\r\n'.join(folded),media_type='text/calendar',headers={'Content-Disposition':'attachment; filename="bridal-appointment.ics"'})

def export(request:Request,kind:str):
 from .exports import csv_text,bride_rows,visit_rows,wait_rows
 if kind not in ('appointments','brides','waitlist'):raise HTTPException(404,'Export not found.')
 with connect() as c:
  shop=core.shop_for(request,c)
  headers,rows={'appointments':visit_rows,'brides':bride_rows,'waitlist':wait_rows}[kind](c,shop['id'])
 return Response(csv_text(headers,rows),media_type='text/csv',headers={'Content-Disposition':f'attachment; filename="{shop["slug"]}-{kind}.csv"'})

for prefix in ('/shop/{slug}','/admin/shops/{slug}'):
 for suffix,endpoint in [('profile',profile_save),('appointment-edit',appointment_edit),('preparation',preparation_save),('waitlist-add',waitlist_add),('waitlist-invite',waitlist_invite),('compose',compose),('message-action',message_action)]:router.add_api_route(prefix+'/'+suffix,endpoint,methods=['POST'])
 for suffix,endpoint in [('availability',availability),('appointment/{ident}/brief',visit_brief),('appointment/{ident}/calendar',calendar_file),('export/{kind}',export)]:router.add_api_route(prefix+'/'+suffix,endpoint,methods=['GET'])
router.add_api_route('/book/{slug}/availability',public_availability,methods=['GET'])

async def staff_schedule(request:Request):
 core.owner_only(request);d=await core.form(request)
 from .working import read_schedule,validate_schedule_change
 with transaction() as c:
  shop=core.shop_for(request,c);u=c.execute("SELECT * FROM users WHERE id=? AND shop_id=? AND role IN ('owner','staff')",(d.get('id'),shop['id'])).fetchone()
  if not u:raise HTTPException(404,'Team member not found.')
  hours=None if d.get('inherit')=='on' else read_schedule(d)
  off=c.execute('SELECT * FROM staff_time_off WHERE user_id=? AND shop_id=?',(u['id'],shop['id'])).fetchall()
  validate_schedule_change(c,shop,u['id'],hours,off)
  if hours is None:c.execute('DELETE FROM staff_schedules WHERE user_id=?',(u['id'],))
  else:c.execute('INSERT INTO staff_schedules VALUES(?,?,?) ON CONFLICT(user_id) DO UPDATE SET hours=excluded.hours',(u['id'],shop['id'],json.dumps(hours)))
  audit(c,core.current(request),'Updated stylist working hours',shop['id'])
 return core.redirect(core.shop_url(request,shop,'settings','Stylist working hours saved'))

async def staff_off(request:Request):
 core.owner_only(request);d=await core.form(request)
 from .working import validate_schedule_change
 with transaction() as c:
  shop=core.shop_for(request,c)
  if d.get('remove'):
   row=c.execute('SELECT * FROM staff_time_off WHERE id=? AND shop_id=?',(d['remove'],shop['id'])).fetchone()
   if not row:raise HTTPException(404,'Time-off entry not found.')
   c.execute('DELETE FROM staff_time_off WHERE id=?',(row['id'],))
  else:
   u=c.execute("SELECT * FROM users WHERE id=? AND shop_id=? AND role IN ('owner','staff')",(d.get('id'),shop['id'])).fetchone()
   if not u:raise HTTPException(404,'Team member not found.')
   first=date.fromisoformat(d.get('from_date',''));last=date.fromisoformat(d.get('to_date',''))
   if not 0<=(last-first).days<=366:raise ValueError('Choose a date range of up to 367 days, ending on or after the first date.')
   all_day=d.get('all_day')=='on';lo=d.get('from_time') or '09:00';hi=d.get('to_time') or '17:00'
   if not all_day and minute(lo)>=minute(hi):raise ValueError('Time off must finish after it starts.')
   block={'id':uid(),'shop_id':shop['id'],'user_id':u['id'],'from_date':first.isoformat(),'to_date':last.isoformat(),'from_time':lo,'to_time':hi,'all_day':int(all_day),'reason':text(d.get('reason'))}
   row=c.execute('SELECT hours FROM staff_schedules WHERE user_id=?',(u['id'],)).fetchone();hours=json.loads(row['hours']) if row else None
   off=list(c.execute('SELECT * FROM staff_time_off WHERE user_id=? AND shop_id=?',(u['id'],shop['id'])).fetchall())+[block]
   validate_schedule_change(c,shop,u['id'],hours,off)
   c.execute('INSERT INTO staff_time_off VALUES(:id,:shop_id,:user_id,:from_date,:to_date,:from_time,:to_time,:all_day,:reason)',block)
  audit(c,core.current(request),'Updated stylist time off',shop['id'])
 return core.redirect(core.shop_url(request,shop,'settings','Stylist time off saved'))

async def reassign_visits(request:Request):
 core.owner_only(request);d=await core.form(request)
 if d.get('confirm')!='on':raise ValueError('Confirm the move after choosing the replacement stylist.')
 from .working import reassign
 with transaction() as c:
  shop=core.shop_for(request,c);count=reassign(c,shop,d.get('source_id'),d.get('target_id'),core.current(request))
 return core.redirect(core.shop_url(request,shop,'settings',f'{count} upcoming visits reassigned. The brides have been queued an email.'))

for prefix in ('/shop/{slug}','/admin/shops/{slug}'):
 for name,endpoint in [('staff-schedule',staff_schedule),('staff-off',staff_off),('reassign',reassign_visits)]:router.add_api_route(prefix+'/'+name,endpoint,methods=['POST'])
