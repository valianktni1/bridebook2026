"""The three short setup screens. Saving a screen never creates a booking or a payment."""
import base64
import json
from fastapi import Request, HTTPException
from starlette.concurrency import run_in_threadpool
from . import main as core, store, booking, collection_import as imports, boutique_site, branding, readiness
from .payments import fee, policy

STEPS = [('boutique','Your boutique',''), ('hours','Hours & visits',''), ('share','Booking page','')]
STAGES = [step[0] for step in STEPS]


def progress(c, shop):
    state = store.settings(c, 'onboarding:'+shop['id'], {})
    reviewed = state.get('done', [])
    # Preserve previous reviews, deferrals and completed setups. A logo alone
    # doesn't mean someone has checked their contact details.
    n = 3 if state.get('complete') else 2 if 'details' in reviewed and 'visits' in reviewed else 1 if 'details' in reviewed else 0
    return {**state, 'done':reviewed, 'total':3, 'count':n, 'next':STAGES[min(2,n)]}


def current_shop(request, c):
    shop = core.shop_for(request,c)
    row = c.execute('SELECT * FROM shops WHERE id=? AND slug=? AND NOT EXISTS '
                    '(SELECT 1 FROM admin_bin WHERE shop=shops.id)', (shop['id'],shop['slug'])).fetchone()
    if not row:
        raise HTTPException(404,'Boutique not found.')
    return dict(row)


def revision(c, shop):
    sid = shop['id']
    return store.digest(json.dumps([readiness.form_fingerprint(c,shop),branding.identity(c,sid),
                                    store.settings(c,'collection-site:'+sid,''),store.settings(c,'onboarding:'+sid,{})],
                                   sort_keys=True))


def check_stage(stage, state):
    if stage not in STAGES:
        raise ValueError('Choose one of the three setup steps.')
    if STAGES.index(stage)>state['count']:
        raise ValueError('Please save the previous step first.')


def page(request):
    with store.connect() as c:
        c.execute('BEGIN')
        shop = current_shop(request,c)
        sid = shop['id']
        state = progress(c,shop)
        stage = request.query_params.get('stage') or state['next']
        check_stage(stage,state)
        visits = c.execute('SELECT * FROM types WHERE shop_id=? AND active=1 ORDER BY duration DESC,name',(sid,)).fetchall()
        ready = readiness.summary(c,shop) if stage=='share' else None
        marker = request.cookies.get('ib_welcome')
        welcome = (stage=='boutique' and core.current(request)['role']=='owner'
                   and marker==store.digest('welcome:'+request.state.session['token']))
        response = core.render(request,'quick-setup.html',tab='setup',stage=stage,stages=STEPS,
                           signup_welcome=welcome,
                           position=STAGES.index(stage),setup_progress=state,shop=shop,visits=visits,
                           hours=json.loads(shop['hours']),days=boutique_site.DAYS,ready=ready,
                           revision=revision(c,shop),rules=policy(c,sid),fee=fee,
                           notice=request.query_params.get('notice',''))
        if marker:
            response.delete_cookie('ib_welcome',path=request.url.path,secure=core.COOKIE_SECURE,
                                   httponly=True,samesite='lax')
        return response


async def discover(request: Request):
    core.owner_only(request)
    d = await core.form(request)
    site = imports.website(d.get('website',''))
    with store.transaction() as c:
        shop = current_shop(request,c)
        denied = store.limited(c,'site-details:'+shop['id'],6,900)
    if denied or not imports.SCAN_SLOTS.acquire(blocking=False):
        raise HTTPException(429,'Website search is busy. Fill in your details or try again later.')
    try:
        result = await run_in_threadpool(boutique_site.discover,site)
    finally:
        imports.SCAN_SLOTS.release()
    return result


def suggestions(value):
    try:
        data = json.loads(value or '{}')
        if not isinstance(data,dict):
            return {}
        result = {}
        for i in range(7):
            item = data.get(str(i))
            if not isinstance(item,dict):
                continue
            if item.get('open') is False:
                result[str(i)] = {'open':False}
            elif item.get('open') is True and booking.minute(item['from']) < booking.minute(item['to']):
                result[str(i)] = {'open':True,'from':item['from'],'to':item['to']}
        return result
    except (TypeError, ValueError, KeyError, RecursionError):
        return {}


async def get_logo(d):
    upload = d.get('logo')
    try:
        if getattr(upload,'filename',None):
            raw = await upload.read(2*1024*1024+1)
        elif d.get('use_logo')=='on' and d.get('site_logo'):
            raw = base64.b64decode(d['site_logo'],validate=True)
        else:
            return None
        if len(raw)>2*1024*1024:
            raise ValueError()
        return (await run_in_threadpool(boutique_site.normal_logo,raw))[0]
    except Exception:
        raise core.FormError('Choose a PNG, JPEG or WebP logo up to 2 MB, or leave it for later.','logo')


def number(d,key,low,high,label,step=1):
    try:
        n = int(d.get(key,''))
        if low<=n<=high and n%step==0:
            return n
    except (ValueError, TypeError):
        pass
    raise core.FormError(f'{label} must be between {low} and {high}'+(' in 15-minute steps.' if step==15 else '.'),key)


def save_boutique(c,shop,user,state,d,filename):
    sid=shop['id']
    name=booking.text(d.get('name'),120)
    if not name:
        raise core.FormError('Enter your boutique name.','name')
    try:
        contact=booking.email(d.get('email',''))
    except ValueError as exc:
        raise core.FormError(str(exc),'email')
    site=imports.website(d['website']) if d.get('website','').strip() else ''
    c.execute('UPDATE shops SET name=?,email=?,phone=?,address=? WHERE id=?',
              (name,contact,booking.text(d.get('phone'),50),booking.text(d.get('address'),500),sid))
    brand=branding.identity(c,sid)
    colour=d.get('colour',branding.DEFAULT).lower()
    branding.palette(colour)
    if colour!=branding.DEFAULT or 'colour' in brand:
        brand['colour']=colour
    if filename:
        brand['logo']=filename
    if brand:
        store.put(c,'brand:'+sid,brand)
    previous=store.settings(c,'collection-site:'+sid,'')
    store.put(c,'collection-site:'+sid,site)
    if previous!=site:
        imports.invalidate(c,sid)
        state.pop('suggested',None)
        state.pop('uncertain',None)
    if site and d.get('source')==d.get('website'):
        state['suggested']=suggestions(d.get('site_hours'))
        state['uncertain']=[day for day in boutique_site.DAYS if day in d.get('check_days','').split(',')]
    state['done']=list(dict.fromkeys([*state.get('done',[]),'details']))
    if site:
        return imports.enqueue(c,shop,user,site)


def save_hours(c,shop,state,d):
    sid=shop['id']
    rooms=number(d,'rooms',1,20,'Fitting rooms')
    buffer=number(d,'buffer',0,120,'Time between visits')
    largest=c.execute("SELECT max(room) FROM appointments WHERE shop_id=? AND date>=? AND status IN ('requested','confirmed')",
                      (sid,booking.today().isoformat())).fetchone()[0] or 1
    if rooms<largest:
        raise core.FormError('Move future visits out of the rooms you want to remove first.','rooms')
    hours=json.loads(shop['hours'])
    for i,day in enumerate(boutique_site.DAYS):
        opened=d.get('open'+str(i))=='on'
        start,end=d.get('from'+str(i)),d.get('to'+str(i))
        if opened:
            if not start or not end or booking.minute(start)>=booking.minute(end):
                raise core.FormError(f'Check opening and closing times for {day}.','to'+str(i))
            hours[i]={'open':True,'from':start,'to':end}
        else:
            hours[i]['open']=False
    if not any(day['open'] for day in hours):
        raise ValueError('Open at least one day so brides can request an appointment.')
    c.execute('UPDATE shops SET hours=?,rooms=?,buffer=? WHERE id=?',(json.dumps(hours),rooms,buffer,sid))
    for visit in c.execute('SELECT * FROM types WHERE shop_id=? AND active=1',(sid,)).fetchall():
        key=visit['id']
        duration=number(d,'length_'+key,15,480,'Visit length',15)
        guests=number(d,'guests_'+key,0,20,'Guest limit')
        public=int(d.get('show_'+key)=='on')
        c.execute('UPDATE types SET duration=?,guests=?,public=? WHERE shop_id=? AND id=?',
                  (duration,guests,public,sid,key))
    shop.update(hours=json.dumps(hours),rooms=rooms,buffer=buffer)
    checks={item['key']:item['ok'] for item in readiness.summary(c,shop)['checks']}
    if not checks['visits']:
        raise ValueError('Make at least one appointment available online.')
    if not checks['team']:
        raise ValueError('No visit fits your team’s weekly hours. Check times, appointment days and stylist availability.')
    state['done']=list(dict.fromkeys([*state.get('done',[]),'visits']))
    state.pop('suggested',None)
    state.pop('uncertain',None)


async def save(request: Request):
    core.owner_only(request)
    d=await core.form(request)
    stage=d.get('stage')
    user=core.current(request)
    task=None
    data=await get_logo(d) if stage=='boutique' else None
    filename=store.uid()+'.png' if data else None
    try:
        with store.transaction() as c:
            shop=current_shop(request,c)
            sid=shop['id']
            root=core.workspace_root(request,shop)
            state=store.settings(c,'onboarding:'+sid,{})
            if d.get('action')=='later':
                state['deferred']=True
                store.put(c,'onboarding:'+sid,state)
                return core.redirect(root+'?tab=overview')
            check_stage(stage,progress(c,shop))
            if revision(c,shop)!=d.get('revision'):
                raise HTTPException(409,'Your settings changed in another window. Reload before continuing.')
            if stage=='boutique':
                task=save_boutique(c,shop,user,state,d,filename)
                if data:
                    (core.DATA/'uploads'/filename).write_bytes(data)
                target='/onboarding?stage=hours'
            elif stage=='hours':
                save_hours(c,shop,state,d)
                target='/onboarding?stage=share'
            else:
                checks=readiness.summary(c,shop)
                if not all(item['ok'] for item in checks['checks'] if item['key'] in ('contact','hours','visits','team')):
                    raise ValueError('Please check your hours and appointment settings before finishing.')
                if d.get('reviewed')=='on':
                    store.put(c,'booking-form-reviewed:'+sid,{'fingerprint':readiness.form_fingerprint(c,shop),
                              'by':user['id'],'at':store.now()})
                state.update(complete=True,completed_at=state.get('completed_at') or store.now())
                target='?tab=overview&notice=Boutique+setup+complete'
            state['deferred']=False
            store.put(c,'onboarding:'+sid,state)
            store.audit(c,user,'Saved boutique setup: '+stage,sid)
    except Exception:
        if filename:
            (core.DATA/'uploads'/filename).unlink(missing_ok=True)
        raise
    response=core.redirect(root+target)
    response.background=task
    return response
