"""Ivory Digital's hosted checkout, separate from a boutique's appointment fees.

Checkout is opt-in. No Connect header, card details or browser assertions of payment.
One reservation per shop, including after a timeout and across multiple worker processes.
"""
import os
import re
import logging
from urllib.parse import urlsplit
import requests
from fastapi import HTTPException
from . import store, boutique_rates as rates

log = logging.getLogger(__name__)
DAY = 86400
ADVANCED_LOOKUP = 'ivory_bridal_advanced_monthly_gbp_40'

def config():
    key = os.getenv('IVORY_BOUTIQUE_KEY','')
    price = os.getenv('IVORY_BOUTIQUE_PRICE','')
    tax = os.getenv('IVORY_BOUTIQUE_TAX','')
    live = key.startswith(('rk_live_','sk_live_'))
    if not re.fullmatch('price_[A-Za-z0-9]+',price) or tax not in ('off','inclusive'):
        return None
    if live:
        if store.BASE!='https://bridebook.ivorydigital.uk' or os.getenv('IVORY_BOUTIQUE_LIVE')!='enabled':
            return None
    elif not key.startswith(('sk_test_','rk_test_')) or urlsplit(store.BASE).hostname=='bridebook.ivorydigital.uk':
        return None
    return dict(key=key,price=price,live=live,tax=tax)

def api(cfg,path,*,data=None,params=None,idem=None):
    headers = {'Authorization':'Bearer '+cfg['key'],'Stripe-Version':'2026-12-16.endive'}
    if idem:
        headers['Idempotency-Key']='ivory-boutique-'+idem
    try:
        r = requests.request('POST' if data is not None else 'GET','https://api.stripe.com/v1/'+path,
                             headers=headers,data=data,params=params,timeout=8,allow_redirects=False)
        if r.status_code==200:
            return r.json()
    except (requests.RequestException,ValueError):
        pass
    raise HTTPException(503,'We couldn’t confirm your Stripe details. Please try again or contact Mark.')

def validate_price(cfg,p):
    interval = p.get('recurring') or {}
    if not (p.get('id')==cfg['price'] and p.get('livemode') is cfg['live']
            and ('product' not in cfg or p.get('product')==cfg['product'])
            and p.get('currency')=='gbp' and p.get('unit_amount')==cfg.get('amount',2000)
            and p.get('billing_scheme')=='per_unit' and not p.get('transform_quantity')
            and interval.get('interval')=='month' and interval.get('interval_count')==1
            and interval.get('usage_type')=='licensed'
            and (cfg['tax']=='off' or p.get('tax_behavior')=='inclusive')):
        raise HTTPException(409,'Please contact Mark to check the monthly plan.')

def advanced_config(cfg):
    """Resolve a single matching recurring price on the same Stripe product."""
    standard=api(cfg,'prices/'+cfg['price'])
    validate_price(cfg,standard)
    if not standard.get('active'):
        raise HTTPException(409,'Check the Standard price before continuing.')
    result=api(cfg,'prices',params={'lookup_keys[]':ADVANCED_LOOKUP,'active':'true','limit':2})
    matches=result.get('data') or []
    if len(matches)!=1 or result.get('has_more'):
        raise HTTPException(409,'Please contact Mark to check the Advanced price.')
    p=matches[0]
    if (not p.get('active') or p.get('lookup_key')!=ADVANCED_LOOKUP or not standard.get('product')
            or p.get('product')!=standard['product'] or not re.fullmatch('price_[A-Za-z0-9]+',p.get('id',''))
            or p['id']==cfg['price']):
        raise HTTPException(409,'We couldn’t verify the Advanced price.')
    advanced=dict(cfg,price=p['id'],amount=4000)
    validate_price(advanced,p)
    return advanced


def summary(c,t):
    row = c.execute("""SELECT b.shop,b.live,b.price,b.phase,b.paid_until,b.ref,a.ref AS advanced FROM boutique_checkout b
        LEFT JOIN advanced_checkouts a ON b.ref=a.ref AND b.price=a.price WHERE shop=?""",(t['shop_id'],)).fetchone()
    phase = row['phase'] if row else ''
    custom = c.execute("SELECT 1 FROM advanced_requests WHERE shop_id=? AND renewal IS NOT NULL AND stage!='Declined'",(t['shop_id'],)).fetchone()
    allowed = (t['state']=='trial' and t['monthly']==2000 and not custom and
               t['expires']<=store.now()+3*DAY and phase in ('','creating','open') and bool(config()))
    amounts=rates.amounts(c,t['shop_id'])
    if row:
        deal=rates.agreement(c,row)
        amounts[deal['plan']]=deal['amount']
    elif t['state']=='active':
        amounts['standard']=t['monthly']
    prices={k:rates.money(n) for k,n in amounts.items()}
    plan='advanced' if row and row['advanced'] else 'standard'
    return dict(prices=prices,amounts=amounts,phase=phase,checkout_ref=row['ref'] if row and phase=='open' else '',
                selected_plan=('advanced' if row['advanced'] else 'standard') if row else '',
                selected_amount=prices[plan],can_pay=allowed,arranged=phase in ('scheduled','paid','attention','review'),
                paid_until=row['paid_until'] if row else 0,custom=bool(custom))

def checkout_data(cfg,r,slug):
    url=store.BASE+'/shop/'+slug+'/trial'
    suffix=''.join(chr(97+int(c,16)) for c in r['ref'][:8])
    label='Ivory Bridal Advanced' if cfg.get('plan')=='advanced' or ('plan' not in cfg and cfg.get('amount')==4000) else 'Ivory Bridal'
    pounds=rates.money(cfg.get('amount',2000))
    values={'integration_identifier':'ivory_bridal_'+suffix,'mode':'subscription','line_items[0][price]':r['price'],'line_items[0][quantity]':1,
            'client_reference_id':r['ref'],'subscription_data[metadata][ivory_ref]':r['ref'],
            'allowed_payment_method_types[0]':'card','payment_method_collection':'always',
            # Direct boutique subscriptions use our own renewal notice and tax settings.
            'managed_payments[enabled]':'false',
            'automatic_tax[enabled]':'true' if cfg['tax']=='inclusive' else 'false',
            'cancel_url':url,'success_url':url+'?checkout=return',
            'expires_at':r['created']+3600,
            'custom_text[submit][message]':f'{label} renews at £{pounds} a month until cancelled. Contact admin@ivorydigital.uk for help or to cancel.'}
    if r['deadline']>r['created']:
        values['subscription_data[billing_cycle_anchor]']=r['deadline']
        values['subscription_data[proration_behavior]']='none'
    return values

def start(shop,deadline,plan='standard',quoted=None):
    cfg=config()
    stamp=store.now()
    sid=shop['id']
    if plan not in ('standard','advanced'):
        raise HTTPException(400,'Choose a monthly plan.')
    with store.transaction() as c:
        t=c.execute('SELECT * FROM boutique_trials WHERE shop_id=?',(sid,)).fetchone()
        if not (t and cfg and str(t['expires'])==deadline and summary(c,t)['can_pay']):
            raise HTTPException(409,'Your plan has changed. Reload your trial page before continuing.')
        offer=rates.offers(c,sid).get(plan)
        reserved=c.execute('''SELECT b.*,a.ref AS advanced FROM boutique_checkout b
            LEFT JOIN advanced_checkouts a ON b.ref=a.ref AND b.price=a.price WHERE shop=?''',(sid,)).fetchone()
        deal=rates.agreement(c,reserved) if reserved else None
        if deal and deal['plan']!=plan:
            raise HTTPException(409,'Another plan is open. Close checkout before choosing again.')
        amount=deal['amount'] if deal else offer['amount'] if offer else rates.DEFAULT[plan]
        if str(amount)!=str(quoted if quoted is not None else rates.DEFAULT[plan]):
            raise HTTPException(409,'The monthly offer changed. Review the price before continuing.')
        if store.limited(c,'trial-checkout:'+sid,10,300):
            raise HTTPException(429,'Please wait a few minutes and try again.')
    # Stripe calls must not hold a database write lock. Check the deadline again on return.
    if deal:
        if bool(reserved['live'])!=cfg['live']:
            raise HTTPException(409,'Review the current checkout.')
        cfg=rates.for_subscription(cfg,deal)
    elif offer:
        cfg=rates.configure(cfg,offer)
    elif plan=='advanced':
        cfg=advanced_config(cfg)
    cfg=dict(cfg,plan=plan,amount=amount)
    with store.transaction() as c:
        t=c.execute('SELECT * FROM boutique_trials WHERE shop_id=?',(sid,)).fetchone()
        if not c.execute('SELECT 1 FROM shops WHERE id=? AND active=1',(sid,)).fetchone() or rates.offers(c,sid).get(plan)!=offer:
            raise HTTPException(409,'Reload to check access and the current price.')
        if not t or str(t['expires'])!=deadline or not summary(c,t)['can_pay']:
            raise HTTPException(409,'Your plan has changed. Reload your trial page.')
        current=c.execute('SELECT ref FROM boutique_checkout WHERE shop=?',(sid,)).fetchone()
        if (current and (not reserved or current['ref']!=reserved['ref'])) or (reserved and not current):
            raise HTTPException(409,'Checkout changed. Review the monthly offer again.')
        created=c.execute("""INSERT OR IGNORE INTO boutique_checkout(shop,deadline,ref,price,live,phase,created,next_check)
                    VALUES(?,?,?,?,?,'creating',?,?)""",
                  (sid,t['expires'],store.uid(),cfg['price'],cfg['live'],stamp,stamp+120)).rowcount
        r=dict(c.execute('SELECT * FROM boutique_checkout WHERE shop=?',(sid,)).fetchone())
        if created:
            rates.reserve(c,r,plan,amount,cfg)
        if created and plan=='advanced':
            c.execute('INSERT INTO advanced_checkouts(ref,price) VALUES(?,?)',(r['ref'],cfg['price']))
        choice=summary(c,t)
        if choice['selected_plan']!=plan or choice['amounts'][plan]!=amount:
            raise HTTPException(409,'Another plan is open in Stripe. Finish it or wait for checkout to expire.')
    if (r['deadline']!=t['expires'] or r['price']!=cfg['price'] or r['live']!=cfg['live']):
        raise HTTPException(409,'Please contact Mark to check your existing payment setup.')
    if r['session']:
        session=api(cfg,'checkout/sessions/'+r['session'])
    else:
        price=api(cfg,'prices/'+cfg['price'])
        validate_price(cfg,price)
        if not price.get('active'):
            raise HTTPException(409,'Please contact Mark about this price.')
        session=api(cfg,'checkout/sessions',data=checkout_data(cfg,r,shop['slug']),idem=r['ref'])
    if not (re.fullmatch('cs_[a-zA-Z0-9_]+',session.get('id','')) and session.get('mode')=='subscription'
            and session.get('livemode') is cfg['live'] and session.get('client_reference_id')==r['ref']):
        raise HTTPException(409,'We could not match this checkout to your boutique.')
    target='/shop/'+shop['slug']+'/trial?checkout=return'
    if session['status']=='open':
        target=session.get('url') or ''
        if urlsplit(target).scheme!='https' or urlsplit(target).netloc!='checkout.stripe.com':
            raise HTTPException(503,'Stripe checkout is unavailable.')
    with store.transaction() as c:
        if not c.execute("""UPDATE boutique_checkout SET session=?,phase='open',next_check=?
             WHERE ref=? AND phase IN ('creating','open') AND (session IS NULL OR session=?)""",
             (session['id'],stamp+120,r['ref'],session['id'])).rowcount:
            raise HTTPException(409,'Refresh to check your subscription.')
    return target

def switch(shop,ref):
    """Retire only this owner's open checkout, never a completed subscription."""
    cfg=config()
    with store.connect() as c:
        row=c.execute("""SELECT b.* FROM boutique_checkout b JOIN boutique_trials t ON b.shop=t.shop_id
            WHERE b.shop=? AND b.ref=? AND b.phase='open' AND b.subscription IS NULL
            AND t.state='trial' AND b.deadline=t.expires""",(shop['id'],ref)).fetchone()
    if not cfg or not row or row['live']!=cfg['live'] or not re.fullmatch('cs_[A-Za-z0-9_]+',row['session'] or ''):
        raise HTTPException(409,'Check your current plan before continuing.')
    result=api(cfg,'checkout/sessions/'+row['session']+'/expire',data={},idem='switch-'+ref)
    if not (result.get('id')==row['session'] and result.get('client_reference_id')==ref
            and result.get('status')=='expired' and result.get('livemode') is cfg['live']
            and not result.get('subscription')):
        raise HTTPException(409,'We couldn’t confirm that checkout closed. Please review your plan.')
    with store.transaction() as c:
        c.execute("""DELETE FROM boutique_checkout WHERE shop=? AND ref=? AND phase='open'
            AND subscription IS NULL AND session=?""",(shop['id'],ref,row['session']))
    return '/shop/'+shop['slug']+'/trial'


def verify(cfg,r):
    if not r['subscription']:
        session=api(cfg,'checkout/sessions/'+r['session'])
        if not (session.get('id')==r['session'] and session.get('mode')=='subscription'
                and session.get('livemode') is cfg['live'] and session.get('client_reference_id')==r['ref']):
            raise ValueError('Unmatched session')
        if session['status']=='expired':
            return 'expired',None,0
        if session['status']!='complete':
            return 'open',None,0
        ident=session['subscription']
    else:
        ident=r['subscription']
    if not re.fullmatch(r'sub_[a-zA-Z0-9]+',ident):
        raise ValueError('Invalid subscription')
    sub=api(cfg,'subscriptions/'+ident,params={'expand[]':'latest_invoice'})
    if not (sub['id']==ident and sub['livemode'] is cfg['live'] and sub['metadata'].get('ivory_ref')==r['ref']
            and sub['collection_method']=='charge_automatically' and not sub['items']['has_more']):
        raise ValueError('Unmatched subscription')
    item,=sub['items']['data']
    validate_price(cfg,item['price'])
    if r['deadline']>r['created'] and sub['billing_cycle_anchor']!=r['deadline']:
        return 'review',ident,0
    if item['quantity']!=1:
        raise ValueError('Unexpected quantity')
    inv=sub.get('latest_invoice') or {}
    until=item.get('current_period_end',0)
    if (sub['status']=='active' and inv.get('status')=='paid' and inv.get('currency')=='gbp'
        and inv.get('amount_paid')==cfg.get('amount',2000) and until>store.now() and not sub.get('cancel_at_period_end')):
        return 'paid',ident,until
    if sub['status'] in ('active','trialing') and sub['billing_cycle_anchor']==r['deadline'] and not sub.get('cancel_at_period_end'):
        if store.now()<r['deadline']+7200 and not inv.get('amount_paid'):
            return 'scheduled',ident,0
    return 'attention',ident,0

def refresh(sid=None):
    """Periodic server reconciliation also covers checkout with a closed browser."""
    cfg=config()
    if not cfg:
        return
    stamp=store.now()
    with store.transaction() as c:
        # A creation failure before handing the URL to a browser can't collect money.
        c.execute("DELETE FROM boutique_checkout WHERE phase='creating' AND session IS NULL AND created<?",(stamp-3700,))
        row=c.execute("""SELECT b.*, a.ref AS advanced FROM boutique_checkout b
             LEFT JOIN advanced_checkouts a ON b.ref=a.ref AND b.price=a.price
             WHERE session IS NOT NULL AND live=?
             AND ((? IS NULL AND next_check<=?) OR shop=?) ORDER BY next_check LIMIT 1""",
             (cfg['live'],sid,stamp,sid)).fetchone()
        if not row:
            return
        r=dict(row)
        c.execute('UPDATE boutique_checkout SET next_check=? WHERE ref=?',(stamp+120,r['ref']))
        try:
            cfg=rates.for_subscription(cfg,rates.agreement(c,r))
        except HTTPException:
            log.warning('Boutique price reference needs review.')
            return
    try:
        phase,ident,until=verify(cfg,r)
    except (ValueError,TypeError,KeyError,AttributeError,HTTPException):
        log.warning('Boutique billing check unavailable. Will retry.')
        return
    with store.transaction() as c:
        cur=c.execute('SELECT * FROM boutique_checkout WHERE ref=?',(r['ref'],)).fetchone()
        if not cur or cur['price']!=r['price'] or cur['phase']!=r['phase'] or cur['paid_until']!=r['paid_until']:
            return
        if phase=='expired':
            c.execute('DELETE FROM boutique_checkout WHERE ref=?',(r['ref'],))
            return
        t=c.execute('SELECT * FROM boutique_trials WHERE shop_id=?',(r['shop'],)).fetchone()
        if not t or t['expires']!=r['deadline'] or t['state']=='paused':
            phase='review'
        if phase=='paid' and t['state']=='trial':
            amount=cfg.get('amount',2000)
            if summary(c,t)['custom']:
                phase='review'
            elif r['advanced']:
                from .advanced_access import activate_paid
                activate_paid(c,r['shop'])
            if phase=='paid':
                c.execute("UPDATE boutique_trials SET state='active',monthly=?,updated=? WHERE shop_id=?",(amount,stamp,r['shop']))
                store.audit(c,None,f'Stripe confirmed the first £{rates.money(amount)} monthly payment',r['shop'])
        delay={'paid':min(6*3600,max(60,until-stamp)), 'scheduled':min(3600,max(60,r['deadline']-stamp)),
               'open':300,'attention':1800,'review':21600}[phase]
        c.execute("""UPDATE boutique_checkout SET phase=?,subscription=?,paid_until=max(paid_until,?),next_check=?
            WHERE ref=?""",(phase,ident,until,stamp+delay,r['ref']))
        if phase!=r['phase'] and phase in ('attention','review'):
            store.queue(c,store.ADMIN,'Ivory Bridal subscription needs a check',
                        'Review the subscription in Stripe and the boutique in Trials. Access has not been changed.\n'
                        +store.BASE+'/admin?tab=trials\nStripe reference '+str(ident),category='trial')
