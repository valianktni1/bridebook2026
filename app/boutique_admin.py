"""Platform-only management. A GET never refreshes Stripe or changes a boutique."""
from datetime import date, datetime
import json
from fastapi import APIRouter, Request, HTTPException
from starlette.concurrency import run_in_threadpool
from . import (admin_bin, advanced_access as access, atelier, boutique_rates as rates,
               boutique_billing as billing, guides, payments, store, trials)
from .advanced import pence
from .admin_overview import describe
from .booking import TZ, email, text
from .checkout import account
from .stripe_setup import record, mode

router = APIRouter()
PATH = '/admin/boutiques/{slug}'


def snapshot(c, slug):
    s = c.execute("""SELECT s.*,(SELECT count(*) FROM users WHERE role='bride' AND shop_id=s.id) brides
        FROM shops s WHERE slug=? AND NOT EXISTS (SELECT 1 FROM admin_bin WHERE shop=s.id)""",(slug,)).fetchone()
    if not s:
        raise HTTPException(404,'Boutique unavailable.')
    sid = s['id']
    t = trials.status(c,sid)
    a = access.enquiry(c,sid)
    b = c.execute('SELECT * FROM boutique_checkout WHERE shop=?',(sid,)).fetchone()
    prices = rates.offers(c,sid)
    state = [dict(s), t, dict(a) if a else None, dict(b) if b else None, prices,
             store.settings(c,'admin-rev:'+sid)]
    revision = store.digest(json.dumps(state, sort_keys=True))
    return s,t,a,b,prices,revision


def action_flags(s,t,a,b):
    active = bool(s['active'])
    trial = bool(active and t and t['state']=='trial' and t['monthly']==2000 and not b)
    basic = not a or a['stage'] in ('New','Contacted',access.TRIAL)
    return dict(profile=True,continue_manual=bool(trial and basic and t['expired'] and not t['custom']),
                pricing=trial and basic and not t['custom'],
                extend=bool(active and t and t['state'] in ('trial','paused') and not b),
                grant=trial and basic and not t['expired'] and not (a and a['stage']==access.TRIAL),
                stop=bool(a and a['stage']==access.TRIAL and not b),
                manual=bool(active and not b and (not t or t['state']=='active')
                            and (not a or a['stage'] in ('New','Contacted','Price agreed',access.MANUAL))),
                suspend=not b or not active)


@router.get(PATH)
def boutique(request:Request,slug:str):
    from . import main
    main.require_admin(request)
    with store.connect() as c:
        c.execute('BEGIN')
        s,t,a,b,prices,rev=snapshot(c,slug)
        sid=s['id']
        info=atelier.adoption(c,[s])[sid]
        row=describe(s,t,b,info,store.now())
        row['protected']=admin_bin.protections(c,sid=sid).get(sid,'')
        team=c.execute("""SELECT name,email,role,active FROM users WHERE shop_id=?
            AND role IN ('owner','staff') ORDER BY role,name""",(sid,)).fetchall()
        owner=next((u for u in team if u['role']=='owner' and u['active']),None)
        metrics=c.execute("""SELECT
          (SELECT count(*) FROM dresses WHERE shop_id=:sid AND active=1) dresses,
          (SELECT count(*) FROM inventory_items WHERE shop_id=:sid AND archived=0) stock,
          (SELECT count(*) FROM order_details WHERE shop_id=:sid) orders""",{'sid':sid}).fetchone()
        activity=c.execute("""SELECT a.created,a.action FROM audit a JOIN users u ON a.actor=u.id
            WHERE a.shop_id=? AND u.shop_id=a.shop_id AND u.role IN ('owner','staff')
            ORDER BY a.id DESC LIMIT 5""",(sid,)).fetchall()
        invoices=c.execute("""SELECT id,number,status,amount,paid,due FROM invoices
             WHERE shop_id=? ORDER BY created DESC LIMIT 10""",(sid,)).fetchall()
        enabled=bool(s['active'] and access.entitled(c,sid) and not (t and t['expired']))
        g=guides.progress(c,a['id']) if a else None
        can=action_flags(s,t,a,b)
        can['grant']=can['grant'] and bool(owner)
        connect='Connected' if account(sid) else 'Setup started' if record(c,sid) else (
                'Not connected' if mode() else 'Platform setup pending')
        prices=rates.labels(c,sid)
        last_reminder=c.execute("""SELECT r.channel,o.status FROM trial_reminders r
            LEFT JOIN outbox o ON o.id=r.mail WHERE r.shop=? AND r.deadline=?""",
            (sid,t['expires'])).fetchone() if t else None
        history=c.execute("""SELECT created,action FROM audit WHERE shop_id=? AND
            (action LIKE 'Stripe confirmed%' OR action LIKE 'Admin plan:%')
            ORDER BY id DESC LIMIT 8""",(sid,)).fetchall()
    return main.render(request,'boutique-admin.html',tab='shops',s=s,t=t,a=a,b=b,row=row,info=info,
        can=can,guide=g,advanced_on=enabled,prices=prices,revision=rev,team=team,contact=owner,
        activity=activity,invoices=invoices,metrics=metrics,connection=connect,history=history,
        last_reminder=last_reminder,notice='Boutique updated.' if request.query_params.get('saved') else '')


def check(c,slug,d):
    s,t,a,b,offers,rev=snapshot(c,slug)
    if d.get('shop_id')!=s['id'] or rev!=d.get('revision'):
        raise HTTPException(409,'The account changed. Reload this boutique and review the details.')
    return s,t,a,b,offers,action_flags(s,t,a,b)


def prepare_prices(offers,amounts):
    result={}
    for plan,n in amounts.items():
        if n==rates.DEFAULT[plan]:
            continue
        if offers.get(plan,{}).get('amount')==n:
            result[plan]=offers[plan]
        else:
            result[plan]=rates.ensure_price(billing.config(),plan,n)
    return result


def new_request(c,s):
    c.execute("""INSERT INTO advanced_requests(id,shop_id,name,email,contact,plan,created,stage)
        VALUES(?,?,?,?,'Platform admin','Boutique account',?,'Contacted')""",
        (store.uid(),s['id'],s['name'],s['email'],store.now()))
    return access.enquiry(c,s['id'])


def manual_plan(c,s,a,d):
    # Existing offline agreements stay separate from Stripe.
    if d.get('level')=='standard':
        if not a or a['stage']!=access.MANUAL:
            raise ValueError('Check the current agreement.')
        if payments.outstanding(c,s['id']) or guides.progress(c,a['id'])['payments_access']:
            raise ValueError('Review outstanding payments and disable payment tools first.')
        c.execute("""UPDATE advanced_requests SET stage='Contacted',base=NULL,extra=NULL,
            renewal=NULL,revision=revision+1 WHERE id=?""",(a['id'],))
        return 'Manual Advanced ended'
    if d.get('level')!='advanced':
        raise ValueError('Choose the agreed level of access.')
    total=pence(d.get('total'))
    notice=None
    if a and a['renewal'] and total>a['base']+a['extra']:
        try:
            notice=date.fromisoformat(d.get('notice_date',''))
        except ValueError:
            raise ValueError('Give the boutique advance notice and record the notification date first.') from None
        if notice>datetime.now(TZ).date() or d.get('notice_given')!='on':
            raise ValueError('Confirm the owner has already received notice of this increase.')
    trial=trials.status(c,s['id'])
    standard=trial['monthly'] if trial else rates.DEFAULT['standard']
    old_base=a['base'] if a and a['renewal'] else standard
    base=min(total,old_base)
    extra=total-base
    try:
        renewal=date.fromisoformat(d.get('renewal',''))
    except ValueError:
        raise ValueError('Choose the next renewal date.') from None
    if renewal<=datetime.now(TZ).date():
        raise ValueError('Choose a future renewal date.')
    a=a or new_request(c,s)
    c.execute("""UPDATE advanced_requests SET stage='Inventory enabled',base=?,extra=?,renewal=?,
        revision=revision+1 WHERE id=?""",(base,extra,renewal.isoformat(),a['id']))
    return 'Manual Advanced £'+rates.money(base+extra)+' monthly from '+renewal.isoformat()+(f' · Notice confirmed for {notice}' if notice else '')


@router.post(PATH)
async def change(request:Request,slug:str):
    from . import main
    main.require_admin(request)
    d=await main.form(request)
    if d.get('confirm')!='on':
        raise ValueError('Confirm this change for the named boutique.')
    op=d.get('operation')
    actor=main.current(request)
    if op=='pricing':
        with store.connect() as c:
            c.execute('BEGIN')
            s,t,a,b,offers,can=check(c,slug,d)
            if not can['pricing']:
                raise HTTPException(409,'This account is locked for billing review.')
        amounts={k:pence(d.get(k)) for k in rates.DEFAULT}
        if min(amounts.values())<100 or max(amounts.values())>999999:
            raise ValueError('Enter £1 to £9,999.99 for each monthly price.')
        # No network calls inside a database lock. Recheck the full snapshot afterwards.
        prepared=await run_in_threadpool(prepare_prices,offers,amounts)
    with store.transaction() as c:
        s,t,a,b,offers,can=check(c,slug,d)
        sid=s['id']
        if not can.get(op):
            raise HTTPException(409,'This change is unavailable. Check the agreement and payment status.')
        if op=='pricing':
            if c.execute("""SELECT 1 FROM outbox WHERE shop_id=? AND category IN ('trial-ending','trial-checkin')
                    AND status IN ('sending','queued','failed')""",(sid,)).fetchone():
                raise ValueError('A reminder is pending. Check Email delivery before changing the offer.')
            store.put(c,'plan-rates:'+sid,prepared)
            message='Offer saved · Standard £'+rates.money(amounts['standard'])+' · Advanced £'+rates.money(amounts['advanced'])
        elif op=='profile':
            name=text(d.get('name'),120)
            if not name:
                raise ValueError('Enter a boutique name.')
            c.execute('UPDATE shops SET name=?,email=?,phone=?,address=? WHERE id=?',
                      (name,email(d.get('email','')),text(d.get('phone'),50),text(d.get('address'),500),sid))
            message='Updated boutique contact details'
        elif op=='continue_manual':
            standard=rates.amounts(c,sid)['standard']
            if a and a['stage']==access.TRIAL:
                access.stop(c,a,actor)
            c.execute("UPDATE boutique_trials SET state='active',monthly=?,updated=? WHERE shop_id=?",
                      (standard,store.now(),sid))
            message='Manual Standard £'+rates.money(standard)+' per month'
        elif op=='extend':
            days=d.get('extension_days')
            if days not in ('7','14','30'):
                raise ValueError('Choose 7, 14 or 30 days.')
            expiry=max(store.now(),t['expires'])+int(days)*86400
            c.execute("UPDATE boutique_trials SET state='trial',expires=?,updated=? WHERE shop_id=?",
                      (expiry,store.now(),sid))
            message='Trial extended by '+days+' days'
        elif op=='grant':
            access.grant(c,a or new_request(c,s),t['expires'],actor)
            message='Free Advanced enabled for remaining trial'
        elif op=='stop':
            access.stop(c,a,actor)
            message='Free Advanced ended'
        elif op=='manual':
            message=manual_plan(c,s,a,d)
        elif op=='suspend':
            if s['active'] and payments.outstanding(c,sid):
                raise ValueError('Review open booking fees and payment plans before suspension.')
            c.execute('UPDATE shops SET active=? WHERE id=?',(int(not s['active']),sid))
            if s['active']:
                c.execute('DELETE FROM sessions WHERE user_id IN (SELECT id FROM users WHERE shop_id=?)',(sid,))
            message='Shop suspended' if s['active'] else 'Shop restored'
        else:
            raise HTTPException(400,'Unknown change.')
        store.put(c,'admin-rev:'+sid,store.uid())
        store.audit(c,actor,'Admin plan: '+message,sid)
    return main.redirect('/admin/boutiques/'+s['slug']+'?saved=1')
