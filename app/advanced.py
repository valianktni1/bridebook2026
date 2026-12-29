"""Enquiries and manual renewal quotes. Inventory access is explicit. No invoice changes."""
import re
from datetime import date, datetime
from decimal import Decimal
from fastapi import APIRouter, HTTPException, Request
from .store import connect, transaction, queue, audit, uid, now
from .booking import email, TZ
from . import advanced_access as access_rules

router = APIRouter()
STAGES = ('New', 'Contacted', 'Price agreed', 'Declined')


def summary(user):
    with connect() as c:
        if user['role'] == 'admin':
            return c.execute("SELECT count(*) FROM advanced_requests WHERE stage='New'").fetchone()[0]
        row = access_rules.enquiry(c,user['shop_id'])
        if not row:
            return None
        result = dict(row,source=row['stage'])
        if access_rules.entitled(c,user['shop_id']):
            result['stage'] = access_rules.MANUAL
        elif row['stage'] in (access_rules.TRIAL,access_rules.PAID):
            result['stage'] = 'Advanced inactive'
        return result


@router.post('/shop/{slug}/advanced')
async def enquire(request: Request, slug: str):
    from . import main as core
    from .trials import status
    user = core.current(request)
    shop = request.state.portal_shop
    if not user or user['role'] != 'owner' or user['shop_id'] != shop['id']:
        raise HTTPException(403)
    data = await core.form(request)
    name = str(data.get('name','')).strip()
    contact = email(str(data.get('email','')))
    if not name or len(name)>150 or not name.isprintable() or not contact.isprintable() or data.get('interest') != 'yes':
        raise ValueError('Check your boutique name and confirm you would like to enquire.')
    sid = shop['id']
    with transaction() as c:
        if not c.execute("SELECT 1 FROM advanced_requests WHERE shop_id=? AND stage!='Declined'", (sid,)).fetchone():
            trial = status(c,sid)
            plan = 'Manual account · check invoice' if not trial else (
                f"Active · £{trial['monthly']/100:.2f}/month" if trial['state']=='active' else 'Trial · no active monthly charge')
            c.execute("""INSERT INTO advanced_requests(id,shop_id,name,email,contact,plan,created)
                         VALUES(?,?,?,?,?,?,?)""",(uid(),sid,name,contact,user['name'],plan,now()))
            body = (f"Boutique: {name}\nAccount: {shop['name']} ({sid})\nContact: {user['name']}\n"
                    f"Email: {contact}\nSubscription: {plan}\nReceived: {datetime.now(TZ):%d %b %Y %H:%M %Z}\n"
                    "The owner has requested information about Advanced features and pricing.")
            queue(c,'sales@ivorydigital.uk','Ivory Digital Bridal – Advanced Upgrade Enquiry',body)
            audit(c,user,'Requested Advanced information',sid)
    return core.redirect('/shop/'+shop['slug']+'?tab=overview&advanced=received')


@router.get('/admin/advanced')
def inbox(request: Request):
    from . import main as core
    core.require_admin(request)
    with connect() as c:
        available=c.execute("""SELECT id,name FROM shops WHERE active=1 AND NOT EXISTS
            (SELECT 1 FROM advanced_requests r WHERE r.shop_id=shops.id AND r.stage!='Declined') ORDER BY name""").fetchall()
        rows=c.execute("""SELECT r.*, s.name AS account, s.slug AS account_slug, t.monthly AS rate, t.expires, t.state FROM advanced_requests r
            JOIN shops s ON s.id=r.shop_id LEFT JOIN boutique_trials t ON t.shop_id=r.shop_id
            ORDER BY (r.stage='New') DESC,r.created DESC""").fetchall()
        from .guides import progress
        guides={r['id']:progress(c,r['id']) for r in rows if r['stage']!='Declined' and access_rules.entitled(c,r['shop_id'])}
        offers={r['id']:access_rules.trial_end(c,r) for r in rows if r['stage'] in ('New','Contacted')}
        from .stripe_setup import mode, record
        from .checkout import account
        states = {r['id']: ('Connected' if account(r['shop_id']) else 'Setup started' if record(c,r['shop_id']) else 'Awaiting boutique setup') for r in rows if r['id'] in guides}
    return core.render(request,'advanced-admin.html',stripe_mode=mode(),stripe_states=states,tab='advanced',offers=offers,guides=guides,rows=rows,available=available,stages=STAGES,
                       notice='Enquiry updated.' if request.query_params.get('saved') else None)


@router.post('/admin/advanced/trial')
async def trial_access(request: Request):
    from . import main as core
    core.require_admin(request)
    data=await core.form(request)
    with transaction() as c:
        row=c.execute('SELECT * FROM advanced_requests WHERE id=?',(data.get('id'),)).fetchone()
        if not row or str(row['revision'])!=data.get('revision'):
            raise HTTPException(409,'Reload Advanced enquiries and check the boutique.')
        if data.get('operation')=='grant' and row['stage'] in ('New','Contacted'):
            access_rules.grant(c,row,data.get('deadline'),core.current(request))
        elif data.get('operation')=='stop' and data.get('confirm')=='yes':
            access_rules.stop(c,row,core.current(request))
        else:
            raise HTTPException(409,'Check the trial status and confirm your change.')
    return core.redirect('/admin/advanced?saved=1')


def pence(value):
    if not re.fullmatch(r'[0-9]{1,6}(?:\.[0-9]{1,2})?',str(value)):
        raise ValueError('Enter an amount in pounds, for example 20.00.')
    return int(Decimal(value)*100)


@router.post('/admin/advanced')
async def update(request: Request):
    from . import main as core
    core.require_admin(request)
    data=await core.form(request)
    stage=data.get('stage')
    if stage not in STAGES:
        raise ValueError('Choose a valid stage.')
    base=extra=renewal=None
    if stage=='Price agreed':
        base,extra=pence(data.get('base')),pence(data.get('extra'))
        renewal=data.get('renewal','')
        if not re.fullmatch(r'\d{4}-\d{2}-\d{2}',renewal) or date.fromisoformat(renewal)<=datetime.now(TZ).date():
            raise ValueError('Choose the next monthly renewal date in the future.')
    with transaction() as c:
        row=c.execute('SELECT * FROM advanced_requests WHERE id=?',(data.get('id'),)).fetchone()
        if not row or row['stage'] not in STAGES or row['stage']=='Declined' or str(row['revision'])!=data.get('revision'):
            raise HTTPException(409,'Reload the enquiry before updating it.')
        if stage=='Price agreed' and c.execute('SELECT 1 FROM boutique_checkout WHERE shop=?',(row['shop_id'],)).fetchone():
            raise ValueError('Review the current Stripe arrangement before agreeing a separate price.')
        c.execute('UPDATE advanced_requests SET stage=?,base=?,extra=?,renewal=?,revision=revision+1 WHERE id=?',
                  (stage,base,extra,renewal,row['id']))
        detail=f' · {base}p + {extra}p from {renewal}' if renewal else ''
        audit(c,core.current(request),'Advanced enquiry · '+stage+detail,row['shop_id'])
    return core.redirect('/admin/advanced?saved=1')


@router.post('/admin/inventory-access')
async def access(request: Request):
    from . import main as core
    core.require_admin(request)
    data = await core.form(request)
    operation = data.get('operation')
    with transaction() as c:
        if operation == 'prepare':
            shop = c.execute('SELECT * FROM shops WHERE id=? AND active=1',(data.get('shop'),)).fetchone()
            if not shop or c.execute("SELECT 1 FROM advanced_requests WHERE shop_id=? AND stage!='Declined'",(shop['id'],)).fetchone():
                raise HTTPException(409,'Check the current boutique list.')
            c.execute("""INSERT INTO advanced_requests(id,shop_id,name,email,contact,plan,created,stage)
                VALUES(?,?,?,?,?,?,?,'Contacted')""",
                (uid(),shop['id'],shop['name'],shop['email'],'Admin quote','Confirm current monthly fee',now()))
            audit(c,core.current(request),'Prepared Advanced quote',shop['id'])
        else:
            if operation not in ('enable','disable') or data.get('confirm')!='yes':
                raise ValueError('Confirm this access change.')
            row = c.execute('SELECT * FROM advanced_requests WHERE id=?',(data.get('id'),)).fetchone()
            enable = operation=='enable'
            expected = 'Price agreed' if enable else 'Inventory enabled'
            if not row or row['stage']!=expected or str(row['revision'])!=data.get('revision'):
                raise HTTPException(409,'Reload the enquiry and check the price.')
            if enable:
                if date.fromisoformat(row['renewal'])<=datetime.now(TZ).date():
                    raise ValueError('Update the next renewal date before enabling inventory.')
                c.execute("UPDATE advanced_requests SET stage='Inventory enabled',revision=revision+1 WHERE id=?",(row['id'],))
            else:
                from .store import settings
                if settings(c,'advanced-guide:'+row['id'],{}).get('enabled_payments'):
                    raise ValueError('Disable payment access first.')
                c.execute("""UPDATE advanced_requests SET stage='Contacted',base=NULL,extra=NULL,
                    renewal=NULL,revision=revision+1 WHERE id=?""",(row['id'],))
            audit(c,core.current(request),f"Inventory {operation} · {row['base']}p + {row['extra']}p from {row['renewal']}",row['shop_id'])
    return core.redirect('/admin/advanced?saved=1')
