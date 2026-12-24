"""Shop-scoped views for Ivory Bridal 2.0. All dates are boutique local."""
from collections import Counter
from datetime import date, datetime, timedelta
import json
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from . import main as core
from .booking import today, email, text, guest_limit, clock, minute
from .profiles import create_bride
from .store import audit, transaction, connect, now, uid, limited, settings, put
from .working import staff_intervals

router = APIRouter()
HOLIDAYS = json.loads(Path(__file__).with_name('holidays.json').read_text())
MEASURES = ('Bust', 'Waist', 'Hips', 'Hollow to hem', 'Heel height')

def countdown(wedding):
    if not wedding:
        return ''
    try:
        days = (date.fromisoformat(wedding) - today()).days
    except ValueError:
        return ''
    if days < 0:
        return ''
    return 'Wedding day' if not days else f'{days} day{"s" if days != 1 else ""} to go'

def holiday_dates(closed):
    start = today().isoformat()
    end = (today()+timedelta(days=365)).isoformat()
    return {region: [(day, title, day in closed) for day, title in rows if start <= day <= end]
            for region, rows in HOLIDAYS.items()}

def performance(brides, appointments, orders, favourites):
    sold = {o['bride_id'] for o in orders}
    attended = [a for a in appointments if a['status']=='attended']
    people = Counter(a['bride_id'] for a in attended)
    statuses = Counter(a['status'] for a in appointments)
    sales = sum(o['total'] for o in orders)
    def rate(group):
        return f'{len(sold.intersection(group))*100/len(group):.0f}%' if group else '—'
    team = {}
    for visit in attended:
        team.setdefault(visit['staff_id'], [visit['stylist'], set()])[1].add(visit['bride_id'])
    return dict(
        conversion=rate(people), attended=len(people), returning=sum(v>1 for v in people.values()),
        sales=sales, average=round(sales/len(orders)) if orders else 0,
        due=sum(max(0, o['total']-o['paid']) for o in orders),
        cancelled=statuses['cancelled'], missed=statuses['no-show'],
        sources=Counter(b['profile']['source'] or 'Not recorded' for b in brides).most_common(),
        designers=Counter(f['designer'] or 'Unlabelled' for f in favourites).most_common(6),
        styles=Counter(f['name'] for f in favourites).most_common(6),
        team=[(name,len(group),rate(group)) for name,group in team.values()])

def capacity(c, shop, team, visits, day, closed):
    if day in closed:
        return []
    # Only subtract time that really intersects the member's working intervals.
    result = []
    for s in team:
        if not s['active']:
            continue
        spans = staff_intervals(c, shop, s['id'], day)
        for a in visits:
            if a['status'] not in ('confirmed','requested','attended') or not (a['exclusive'] or a['staff_id']==s['id']):
                continue
            start = minute(a['time'])
            end = start + a['duration'] + shop['buffer']
            spans = [(l,h) for lo,hi in spans for l,h in ((lo,min(start,hi)),(max(end,lo),hi)) if h>l]
        result.append((s['name'], [f'{clock(lo)}–{clock(hi)}' for lo,hi in spans]))
    return result

def studio_data(c, shop, role, tab, selected, team, visits, appointments, brides, dresses, favourites, detail, closed):
    sid = shop['id']
    owner = role in ('owner','admin')
    data = dict(measures=MEASURES, countdown=countdown)
    if tab=='settings' and owner:
        data['holidays']=holiday_dates(closed)
    if tab=='overview':
        data['capacity']=capacity(c,shop,team,visits,selected,closed)
        if owner:
            orders=c.execute("SELECT * FROM bridal_orders WHERE shop_id=? AND stage NOT IN ('Considering','Cancelled')",(sid,)).fetchall()
            data['insights']=performance(brides,appointments,orders,favourites)
            data['holiday_review']=today().month in (11,12,1) and settings(c,'holiday-review:'+sid)!=review_year()
    if tab=='dresses':
        silhouettes=settings(c,'silhouettes:'+sid,{})
        counts=Counter(f['id'] for f in favourites)
        for gown in dresses:
            gown.update(silhouette=silhouettes.get(gown['id'],''),loved=counts[gown['id']])
        if role=='owner' and c.execute("SELECT 1 FROM advanced_requests WHERE shop_id=? AND stage='Inventory enabled'",(sid,)).fetchone():
            data['stock_flags']={r['dress_id']:r['low'] for r in c.execute(
                'SELECT dress_id,MAX(qty<=threshold) AS low FROM inventory_items WHERE shop_id=? AND archived=0 GROUP BY dress_id',(sid,))}
            data['order_counts']=dict(c.execute("SELECT dress_id,count(*) FROM bridal_orders WHERE shop_id=? AND stage IN ('Ordered','Awaiting arrival') GROUP BY dress_id",(sid,)))
    if detail:
        bid=detail['id']
        data['measure_history']=c.execute('SELECT * FROM fitting_records WHERE shop_id=? AND bride_id=? ORDER BY created DESC,rowid DESC',(sid,bid)).fetchall()
        data['sent_history']=c.execute("""SELECT subject,status,created FROM outbox WHERE shop_id=? AND user_id=?
            AND category NOT IN ('account','billing','trial','trial-verify','launch-check') ORDER BY created DESC LIMIT 30""",(sid,bid)).fetchall()
        data['reactions']=[]
        by_name={d['name'].casefold():d for d in dresses}
        for a in reversed(appointments):
            if a['bride_id']!=bid:
                continue
            for line in (a['staff_notes'] or '').splitlines():
                name,sep,verdict=line.rpartition(' — ')
                if sep and verdict in ('Loved it','Maybe','Not for me','The one'):
                    data['reactions'].append((name,verdict,a['date'],by_name.get(name.casefold())))
    return data

def review_year():
    return today().year + int(today().month>=11)

async def holiday_review(request:Request):
    core.owner_only(request)
    await core.form(request)
    with transaction() as c:
        shop=core.shop_for(request,c)
        put(c,'holiday-review:'+shop['id'],review_year())
        audit(c,core.current(request),'Reviewed bank holiday dates',shop['id'])
    return core.redirect(core.shop_url(request,shop,'overview','Holiday reminder dismissed for this season'))

async def measurements(request:Request):
    d=await core.form(request)
    values=[]
    for label in MEASURES:
        raw=text(d.get(label))
        if raw and not 0<=float(raw)<=400:
            raise ValueError('Check the measurements in centimetres.')
        values.append(f'{label} {float(raw):g} cm' if raw else '')
    if not any(values):
        raise ValueError('Add at least one measurement.')
    with transaction() as c:
        shop=core.shop_for(request,c)
        b=c.execute("SELECT id FROM users WHERE shop_id=? AND id=? AND role='bride'",(shop['id'],d.get('bride'))).fetchone()
        if not b:
            raise HTTPException(404)
        c.execute('INSERT INTO fitting_records(shop_id,bride_id,created,summary) VALUES(?,?,?,?)',
                  (shop['id'],b['id'],now(),' · '.join(filter(None,values))))
        audit(c,core.current(request),'Saved measurements for '+b['id'],shop['id'])
    return core.redirect(core.shop_url(request,shop,'brides','Measurements recorded')+'&bride='+b['id'])

@router.post('/book/{slug}/waiting')
async def waiting(request:Request,slug:str):
    d=await core.form(request)
    with transaction() as c:
        blocked=limited(c,'wait:'+request.client.host,20,3600)
    if blocked:
        raise HTTPException(429,'Please contact the boutique for help.')
    if d.get('privacy')!='on' or d.get('company'):
        raise ValueError('Please agree to share your request with the boutique.')
    first=date.fromisoformat(d.get('from_date',''))
    last=date.fromisoformat(d.get('to_date',''))
    count=int(d.get('guests',0))
    address=email(d.get('email',''))
    if not today()<=first<=last<=today()+timedelta(days=365):
        raise ValueError('Choose a date range within the next year.')
    if not text(d.get('name')) or len(text(d.get('phone')))<5:
        raise ValueError('Add a name and phone number.')
    with transaction() as c:
        shop=c.execute('SELECT * FROM shops WHERE slug=? AND active=1',(slug,)).fetchone()
        if not shop:
            raise HTTPException(404)
        sid=shop['id']
        from .trials import writable
        writable(c,sid)
        t=c.execute('SELECT * FROM types WHERE shop_id=? AND id=? AND public=1 AND active=1',(sid,d.get('type_id'))).fetchone()
        if not t or not 0<=count<=guest_limit(t,first.isoformat()):
            raise ValueError('Check the visit type and guest limit for your first date.')
        existing=c.execute('SELECT * FROM users WHERE shop_id=? AND email=?',(sid,address)).fetchone()
        # Never edit contact details or send an account invitation from an anonymous request.
        if not existing or (existing['role']=='bride' and existing['active']):
            bid=existing['id'] if existing else create_bride(c,shop,dict(name=d['name'],phone=d['phone'],email=address))
            duplicate=c.execute("""SELECT 1 FROM waitlist WHERE shop_id=? AND user_id=? AND type_id=?
                AND from_date=? AND to_date=? AND status IN ('waiting','contacted')""",(sid,bid,t['id'],first.isoformat(),last.isoformat())).fetchone()
            if not duplicate:
                c.execute("""INSERT INTO waitlist(id,shop_id,user_id,preferred,notes,status,created,type_id,from_date,to_date,guests)
                    VALUES(?,?,?,?,?,'waiting',?,?,?,?,?)""",(uid(),sid,bid,text(d.get('preferred')),
                    'Website request · confirm contact and dates before offering a visit.',now(),t['id'],first.isoformat(),last.isoformat(),count))
                audit(c,None,'Website cancellation list request',sid)
    return core.redirect('/book/'+slug+'?waiting=received')

@router.get('/bride/visits/{ident}/calendar')
def personal_calendar(request:Request,ident:str):
    from .studio import calendar_response
    u=core.current(request)
    with connect() as c:
        shop=core.shop_for(request,c)
        row=c.execute("""SELECT a.*,t.name AS type_name,u.name AS stylist FROM appointments a
            JOIN users u ON u.id=a.staff_id JOIN types t ON t.id=a.type_id
            WHERE a.shop_id=? AND a.bride_id=? AND a.id=? AND a.status='confirmed'""",
            (shop['id'],u['id'],ident)).fetchone()
        if not row:
            raise HTTPException(404)
        return calendar_response(shop,{**dict(row),'bride_name':u['name']})

for prefix in ('/shop/{slug}', '/admin/shops/{slug}'):
    router.add_api_route(prefix+'/measurements',measurements,methods=['POST'])
    router.add_api_route(prefix+'/holiday-review',holiday_review,methods=['POST'])

def adoption(c, shops):
    """Use existing events only. No tracking pixels or guessed login times."""
    from .onboarding import STEPS, progress
    titles = {key: title for key,title,_ in STEPS}
    result = {}
    events = dict(c.execute("""SELECT a.shop_id, max(a.created)
        FROM audit a JOIN users u ON u.id=a.actor AND u.shop_id=a.shop_id
        WHERE u.role IN ('owner','staff') GROUP BY a.shop_id"""))
    visits = dict(c.execute('SELECT shop_id,count(*) FROM appointments GROUP BY shop_id'))
    for s in shops:
        p=progress(c,s)
        result[s['id']]=dict(setup=p, next=titles[p['next']], last=events.get(s['id']), visits=visits.get(s['id'],0))
    return result
