"""Resumable owner setup; reuses normal validated workspace forms."""
import json
from fastapi import APIRouter,Request,HTTPException
from . import main as core
from .store import connect,transaction,settings,put,audit,now
from .branding import identity
from .booking import today
from .journey import preferences
router=APIRouter()
from . import quick_setup
from .quick_setup import STEPS, progress
EDITORS=[('brand','Your look','Make it feel like your boutique.'),('details','Your boutique','Check contact details, rooms and opening hours.'),('visits','Your appointments','Choose visit lengths, guests and booking days.'),('team','Your team','Invite stylists and check their working hours.'),('collection','Your collection','Add gowns now, or build the collection later.'),('workflow','Booking & emails','Set confirmation, reminders and change rules.'),('website','Your booking form','Preview the bride experience and copy your link.'),('tour','Your everyday tools','Know where to find the little things that help.')]
KEYS=[s[0] for s in EDITORS]
def destination(c,u):
 if u['role']!='owner':return core.home(u)
 s=c.execute('SELECT * FROM shops WHERE id=?',(u['shop_id'],)).fetchone();p=progress(c,s)
 return '/shop/'+s['slug']+'/onboarding' if not p.get('complete') and not p.get('deferred') else core.home(u)
def get_step(request):
 step=request.query_params.get('step','')
 if step and step not in KEYS:raise ValueError('Choose a setup step from the list.')
 return step
async def page(request:Request):
 core.owner_only(request)
 if not get_step(request):return quick_setup.page(request)
 with connect() as c:
  shop=dict(core.shop_for(request,c));sid=shop['id'];state=progress(c,shop);step=get_step(request)
  team=[dict(r) for r in c.execute("SELECT * FROM users WHERE shop_id=? AND role IN ('owner','staff') ORDER BY name",(sid,))]
  schedules={r['user_id']:json.loads(r['hours']) for r in c.execute('SELECT * FROM staff_schedules WHERE shop_id=?',(sid,))}
  for s in team:s.update(working=schedules.get(s['id'],json.loads(shop['hours'])),inherits_hours=s['id'] not in schedules,time_off=[])
  types=[dict(r) for r in c.execute('SELECT * FROM types WHERE shop_id=? ORDER BY duration DESC',(sid,))]
  dresses=[dict(r) for r in c.execute('SELECT * FROM dresses WHERE shop_id=? AND active=1',(sid,))]
  smtp=settings(c,'smtp',{});email_ready=bool(smtp.get('enabled') and smtp.get('host') and smtp.get('from_email'))
  workflow=preferences(c,sid)
  from .readiness import summary
  readiness=summary(c,shop) if step in ('tour','website') else None
 return core.render(request,'onboarding.html',shop=shop,step=step,steps=EDITORS,setup_progress=state,step_index=KEYS.index(step),tab='setup',team=team,types=types,dresses=dresses,hours=json.loads(shop['hours']),workflow=workflow,email_ready=email_ready,launch_readiness=readiness,today=today().isoformat(),notice=request.query_params.get('notice',''))
async def advance(request:Request):
 core.owner_only(request);d=await core.form(request);step=d.get('step')
 if step not in KEYS:raise ValueError('Choose a setup step from the list.')
 with transaction() as c:
  s=core.shop_for(request,c);state=progress(c,s)
  if d.get('action')=='later':
   state['deferred']=True;put(c,'onboarding:'+s['id'],state);return core.redirect(core.workspace_root(request,s))
  if d.get('reviewed')!='on':raise ValueError('Please confirm you have checked this step before continuing.')
  if step in ('details','tour') and (not s['name'] or not s['email'] or not any(h['open'] for h in json.loads(s['hours']))):raise ValueError('Add your contact details and at least one open day before continuing.')
  if step in ('visits','tour') and not c.execute('SELECT 1 FROM types WHERE shop_id=? AND active=1 AND public=1',(s['id'],)).fetchone():raise ValueError('Make at least one appointment type available online before continuing.')
  if step in ('team','tour') and not c.execute("SELECT 1 FROM users WHERE shop_id=? AND active=1 AND role IN ('owner','staff')",(s['id'],)).fetchone():raise ValueError('You need at least one active team member.')
  if step=='tour' and any(k not in state['done'] for k in KEYS[:-1]):raise ValueError('Please review the earlier setup steps before finishing.')
  state['done']=list(dict.fromkeys([*state['done'],step]));state['deferred']=False
  if step=='tour':state.update(complete=True,completed_at=now())
  put(c,'onboarding:'+s['id'],state);audit(c,core.current(request),'Reviewed boutique setup: '+step,s['id'])
 target=core.workspace_root(request,s)
 return core.redirect(target+'?notice=Your+boutique+setup+is+complete' if step=='tour' else target+'/onboarding?step='+KEYS[KEYS.index(step)+1])
for prefix in ('/shop/{slug}','/admin/shops/{slug}'):
 router.add_api_route(prefix+'/onboarding',page,methods=['GET'])
 router.add_api_route(prefix+'/onboarding',advance,methods=['POST'])
 router.add_api_route(prefix+'/onboarding/save',quick_setup.save,methods=['POST'])
 router.add_api_route(prefix+'/onboarding/website',quick_setup.discover,methods=['POST'])
