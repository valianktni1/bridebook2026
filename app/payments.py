"""Boutique payments, separate from the platform's own subscription invoices."""
from datetime import date, timedelta
from fastapi import APIRouter, HTTPException, Request
from .store import connect,transaction,settings,put,queue,now,uid,audit
from .inventory import owner
from .booking import today
from .advanced import pence

router=APIRouter()


def access(c,sid):
    row=c.execute("SELECT id,revision FROM advanced_requests WHERE shop_id=? AND stage='Inventory enabled'",(sid,)).fetchone()
    if row:
        key='advanced-guide:'+row['id']
        g=settings(c,key,{})
        if g.get('enabled_payments'):
            return key,g
    return None,{}


def fee(rules,tid):
    if rules.get('fee')=='all':
        return rules['flat']
    return rules.get('amounts',{}).get(tid,0)


def policy(c,sid):
    return access(c,sid)[1].get('published',{})


def quote(rules,tid):
    from .store import digest
    amount=fee(rules,tid)
    return digest(str((tid,amount,rules.get('credit'),rules.get('terms'),rules.get('method')))) if amount else ''


def money(n):
    return f'£{n//100:,}.{n%100:02}'


@router.post('/admin/advanced/payments')
async def grant(request:Request):
    from . import main
    main.require_admin(request)
    d=await main.form(request)
    with transaction() as c:
        row=c.execute("SELECT * FROM advanced_requests WHERE id=? AND stage='Inventory enabled'",(d.get('id'),)).fetchone()
        if not row or str(row['revision'])!=d.get('revision'):
            raise HTTPException(409,'Reload Advanced enquiries.')
        key='advanced-guide:'+row['id']
        g=settings(c,key,{})
        on=d.get('enable')=='yes'
        if d.get('confirm')!='yes' or d.get('enable') not in ('yes','no'):
            raise ValueError('Confirm this change first.')
        if not on and outstanding(c,row['shop_id']):
            raise ValueError('Resolve outstanding booking fees and active payment plans first.')
        if bool(g.get('enabled_payments'))==on:
            raise HTTPException(409,'This access has already changed.')
        if not on:
            c.execute("UPDATE outbox SET status='cancelled' WHERE shop_id=? AND status='queued' AND category='dress-reminder'",(row['shop_id'],))
        g.update(enabled_payments=on,preview=on)
        g.pop('published',None)
        if 'payments' in g:
            g['payments']['revision']+=1
        put(c,key,g)
        c.execute('UPDATE advanced_requests SET revision=revision+1 WHERE id=?',(row['id'],))
        audit(c,main.current(request),'Payments access '+('enabled' if on else 'disabled'),row['shop_id'])
    return main.redirect('/admin/advanced?saved=1')


def outstanding(c,sid):
    return c.execute("""SELECT 1 FROM booking_fees f JOIN appointments a ON a.id=f.visit
      WHERE f.shop_id=? AND f.paid<f.amount AND a.status IN ('requested','confirmed')
      UNION ALL SELECT 1 FROM dress_dues d JOIN bridal_orders o ON o.bride_id=d.bride
      WHERE d.shop_id=? AND o.paid<o.total AND o.stage!='Cancelled' LIMIT 1""",(sid,sid)).fetchone()


def authorised(c,request):
    shop=owner(request,c)
    key,g=access(c,shop['id'])
    if not key:
        raise HTTPException(403)
    return shop,key,g


@router.post('/shop/{slug}/payments/settings')
async def publish(request:Request,slug:str):
    from . import main
    from .checkout import account
    d=await main.form(request)
    with transaction() as c:
        shop,key,g=authorised(c,request)
        sid=shop['id']
        draft=g.setdefault('payments',dict(step=1,done=[],revision=0))
        if str(draft['revision'])!=d.get('revision'):
            raise HTTPException(409,'Reload your payment settings.')
        if d.get('operation')=='free':
            if g.get('published'):
                g['published'].update(fee='free',flat=0,amounts={},credit=False)
        elif d.get('operation')=='publish' and d.get('confirm')=='yes':
            if set(draft['done'])!=set(range(1,6)):
                raise ValueError('Complete and save the five setup steps first.')
            rules=dict(draft)
            if rules['fee']=='some' and set(rules['amounts'])!={t[0] for t in c.execute('SELECT id FROM types WHERE shop_id=? AND active=1',(sid,))}:
                raise ValueError('Review appointment types in step 2.')
            if rules['fee']!='free':
                if rules['method']=='later':
                    raise ValueError('Choose how to take payments in step 1.')
                if rules['method'] in ('online','both') and not account(sid):
                    raise ValueError('Stripe is not connected. Choose offline in step 1 or contact Mark.')
                terms=d.get('terms','').strip()
                if not 1<=len(terms)<=350 or not terms.isprintable():
                    raise ValueError('Add a short payment and cancellation policy on one line.')
                rules['terms']=terms
                if any(0<x<100 for x in [rules['flat'],*rules['amounts'].values()]):
                    raise ValueError('Use at least £1 for paid appointments.')
            g['published']=rules
        else:
            raise ValueError('Review and confirm your settings.')
        draft['revision']+=1
        if d.get('operation')=='publish':
            c.execute("UPDATE outbox SET status='cancelled' WHERE shop_id=? AND status='queued' AND category='dress-reminder'",(sid,))
        put(c,key,g)
        audit(c,request.state.user,'Updated payment rules · '+g.get('published',{}).get('fee','free'),sid)
    if d.get('return_to')=='setup':
        return main.redirect(f'/shop/{slug}/onboarding?step=visits')
    return main.redirect(f'/shop/{slug}/payments?saved=1')


def prepare(c,shop,t,d):
    rules=policy(c,shop['id'])
    amount=fee(rules,t['id'])
    if d.get('quote_'+t['id'],'')!=quote(rules,t['id']):
        raise ValueError('Appointment fees have changed. Refresh the booking page and review the price.')
    if amount and rules['method'] in ('online','both'):
        from .checkout import account
        if not account(shop['id']):
            raise ValueError('Online payments are temporarily unavailable. Please contact the boutique.')
    if amount and d.get('accept_fee')!='yes':
        raise ValueError('Please accept the appointment fee before requesting this visit.')
    return rules,amount


def add_fee(c,shop,visit,rules,amount):
    from .store import BASE
    from .checkout import account
    capability=uid()
    online=rules['method'] in ('online','both')
    c.execute("""INSERT INTO booking_fees(visit,shop_id,amount,credit,terms,auto,token,method,account)
                 VALUES(?,?,?,?,?,?,?,?,?)""",(visit,shop['id'],amount,int(rules['credit']),rules['terms'],
                 shop['auto_confirm'],capability,rules['method'],account(shop['id']) if online else ''))
    text=f"Appointment fee: {money(amount)}. {rules['terms']}"
    if rules['credit']:
        text+=' This fee can be credited towards your dress.'
    if online:
        text+=f' Pay securely: {BASE}/pay/{capability}'
    return text


def check_visit(c,visit,status,tid):
    f=c.execute('SELECT f.*,a.type_id FROM booking_fees f JOIN appointments a ON a.id=f.visit WHERE f.visit=?',(visit,)).fetchone()
    if f and f['session'] and status in ('cancelled','no-show'):
        raise ValueError('A payment is in progress. Contact the boutique to resolve checkout before cancelling.')
    if f and (tid!=f['type_id'] or (status in ('confirmed','attended') and f['paid']<f['amount'])):
        raise ValueError('Keep the original appointment type and settle the fee in Payments before confirming.')


def log(c,sid,bid,target,amount,method,actor,receipt=True):
    ident=uid()
    c.execute('INSERT INTO shop_payments VALUES(?,?,?,?,?,?,?,?)',(ident,sid,bid,target,amount,method,actor,now()))
    if receipt:
        shop=c.execute('SELECT name,email FROM shops WHERE id=?',(sid,)).fetchone()
        user=c.execute('SELECT email FROM users WHERE id=? AND shop_id=?',(bid,sid)).fetchone()
        label='Refund' if amount<0 else 'Payment'
        purpose='Dress order' if target=='order' else 'Appointment fee'
        queue(c,user['email'],label+' receipt · '+shop['name'],
              f"{purpose} · {label} {money(abs(amount))} · {method}\nReference {ident[:12]}\n{shop['email']}",sid,bid,category='billing')


def settle(c,f,amount,method,actor,receipt=True):
    paid=f['paid']+amount
    if not 0<=paid<=f['amount'] or not amount or f['credited']:
        raise ValueError('Check the outstanding fee and any dress credit already used.')
    c.execute('UPDATE booking_fees SET paid=?,revision=revision+1 WHERE visit=?',(paid,f['visit']))
    log(c,f['shop_id'],f['bride_id'],f['visit'],amount,method,actor,receipt)
    if method=='Stripe':
        shop=c.execute('SELECT email FROM shops WHERE id=?',(f['shop_id'],)).fetchone()
        queue(c,shop['email'],'Online appointment payment received',
              f"Received {money(amount)} for {f['date']} at {f['time']} UK time. Check the diary for the visit status.",f['shop_id'])
    if paid==f['amount'] and f['auto'] and f['status']=='requested':
        c.execute("UPDATE appointments SET status='confirmed',updated=?,revision=revision+1 WHERE id=?",(now(),f['visit']))
        queue(c,f['email'],'Your appointment is confirmed',f"Thank you. Your visit on {f['date']} at {f['time']} UK time is confirmed.",f['shop_id'],f['bride_id'],appointment=f['visit'])


VISITS="""SELECT f.*,a.bride_id,a.date,a.time,a.status,u.name,u.email FROM booking_fees f
 JOIN appointments a ON f.visit=a.id AND a.shop_id=f.shop_id JOIN users u ON u.id=a.bride_id AND u.shop_id=f.shop_id"""
ORDERS="""SELECT o.*,u.name,u.email,x.deposit FROM bridal_orders o JOIN users u ON u.id=o.bride_id
 JOIN order_details x ON x.bride_id=o.bride_id AND x.shop_id=o.shop_id WHERE o.shop_id=?"""


def suggested(rules,total):
    value=rules.get('amount',0)
    if rules.get('deposit')=='percent':
        return (total*value+5000)//10000
    return min(total,value)


@router.get('/shop/{slug}/payments')
def desk(request:Request,slug:str):
    from . import main
    from .checkout import account
    with connect() as c:
        shop,key,g=authorised(c,request)
        sid=shop['id']
        from .stripe_setup import mode, record
        stripe_mode = mode()
        started = bool(record(c, sid))
        rules=g.get('published',{})
        visits=c.execute(VISITS+' WHERE f.shop_id=? ORDER BY a.date DESC',(sid,)).fetchall()
        types=c.execute("SELECT id,name FROM types WHERE shop_id=? AND active=1 ORDER BY name",(sid,)).fetchall()
        orders=[dict(o,suggestion=suggested(rules,o['total'])) for o in c.execute(ORDERS+' ORDER BY o.updated DESC',(sid,))]
        dues=c.execute('SELECT * FROM dress_dues WHERE shop_id=? ORDER BY day',(sid,)).fetchall()
        history=c.execute("""SELECT p.*,u.name FROM shop_payments p JOIN users u ON u.id=p.bride
                             WHERE p.shop_id=? ORDER BY p.created DESC,p.rowid DESC""",(sid,)).fetchall()
    from .guides import METHODS,FEES,DEPOSITS,TIMES
    return main.render(request,'payments.html',shop=shop,types=types,methods=METHODS,fees=FEES,deposits=DEPOSITS,times=TIMES,tab='payments',visits=visits,orders=orders,dues=dues,
        rules=rules,draft=g.get('payments',{}),connected=bool(account(sid)),stripe_mode=stripe_mode,stripe_started=started,history=history,
        notice='Saved.' if request.query_params.get('saved') else None)


def plan(c,sid,o,raw):
    days=raw.getlist('due_day')
    amounts=raw.getlist('due_amount')
    if len(days)!=len(amounts) or len(days)>24:
        raise ValueError('Use up to 24 instalments.')
    running=o['paid']
    last=''
    c.execute('DELETE FROM dress_dues WHERE shop_id=? AND bride=?',(sid,o['bride_id']))
    for day,value in zip(days,amounts):
        if not day and not value:
            continue
        part=pence(value)
        if not part or not day or date.fromisoformat(day)<=today() or day<=last:
            raise ValueError('Use positive amounts and future dates in order.')
        running+=part
        last=day
        c.execute('INSERT INTO dress_dues VALUES(?,?,?,?,?)',(sid,o['bride_id'],day,running,part))
    if last and running!=o['total']:
        raise ValueError('The instalments must add up to the remaining balance.')
    return last


@router.post('/shop/{slug}/payments')
async def record(request:Request,slug:str):
    from . import main
    data=await main.form(request)
    raw=await request.form()
    action=data.get('action')
    user=request.state.user
    with transaction() as c:
        shop,_,g=authorised(c,request)
        sid=shop['id']
        ref=data.get('target')
        method=data.get('method')
        send=data.get('receipt')=='yes'
        if data.get('confirm')!='yes':
            raise ValueError('Confirm the change before saving.')
        if action in ('payment','refund','deposit'):
            amount=pence(data.get('value'))
            if not amount or method not in ('Cash','Bank transfer','Card terminal'):
                raise ValueError('Check the payment amount and method.')
            if action=='refund':
                amount=-amount
        elif action not in ('plan','credit'):
            raise ValueError('Choose a payment action.')
        if data.get('kind')=='visit':
            f=c.execute(VISITS+' WHERE f.shop_id=? AND f.visit=?',(sid,ref)).fetchone()
            if not f or str(f['revision'])!=data.get('revision'):
                raise HTTPException(409,'Reload the appointment.')
            if action not in ('payment','refund') or f['session'] or (amount>0 and (f['status']=='cancelled' or f['method']=='online')):
                raise ValueError('Check the visit status or open online checkout.')
            settle(c,f,amount,method,user['id'],send)
        else:
            o=c.execute(ORDERS+' AND o.bride_id=?',(sid,ref)).fetchone()
            if not o or str(o['revision'])!=data.get('revision'):
                raise HTTPException(409,'Reload the order.')
            paid=o['paid']
            due=o['balance_due']
            if o['stage']=='Cancelled' and action!='refund':
                raise ValueError('This order was cancelled.')
            if action=='plan':
                due=plan(c,sid,o,raw)
            else:
                if action=='credit':
                    f=c.execute(VISITS+' WHERE f.shop_id=? AND f.visit=? AND a.bride_id=?',(sid,data.get('visit'),ref)).fetchone()
                    if not f or not f['credit'] or f['credited'] or f['paid']!=f['amount'] or f['status']=='cancelled':
                        raise ValueError('Choose an eligible fee for this customer.')
                    amount=f['paid']
                    method='Appointment credit'
                    c.execute('UPDATE booking_fees SET credited=1,revision=revision+1 WHERE visit=?',(f['visit'],))
                paid+=amount
                credits=c.execute('SELECT coalesce(sum(amount),0) FROM booking_fees f JOIN appointments a ON a.id=f.visit WHERE f.shop_id=? AND a.bride_id=? AND f.credited=1',(sid,ref)).fetchone()[0]
                if not credits<=paid<=o['total']:
                    raise ValueError('Check the outstanding balance and any credits applied.')
                log(c,sid,ref,'order',amount,method+(' · Deposit' if action=='deposit' else ''),user['id'],send)
                if action=='deposit':
                    if o['deposit']:
                        raise ValueError('A deposit is already recorded on this order.')
                    c.execute('UPDATE order_details SET deposit=? WHERE bride_id=? AND shop_id=?',(amount,ref,sid))
                if paid<o['deposit']:
                    c.execute('UPDATE order_details SET deposit=? WHERE bride_id=? AND shop_id=?',(paid,ref,sid))
            c.execute('UPDATE bridal_orders SET paid=?,balance_due=?,revision=revision+1,updated=? WHERE shop_id=? AND bride_id=?',(paid,due,now(),sid,ref))
            cancel_mail(c,sid,ref)
        audit(c,user,'Payments · '+action+' · '+ref,sid)
    return main.redirect(f'/shop/{slug}/payments?saved=1')


def cancel_mail(c,sid,bid):
    c.execute("UPDATE outbox SET status='cancelled' WHERE shop_id=? AND user_id=? AND status='queued' AND category='dress-reminder'",(sid,bid))


def guard_order(c,sid,old,paid,total,stage):
    if not old:
        return
    bid=old['bride_id']
    if paid!=old['paid'] and c.execute("SELECT 1 FROM shop_payments WHERE shop_id=? AND bride=? AND target='order'",(sid,bid)).fetchone():
        raise ValueError('Record payments or refunds from Payments to preserve the receipt history.')
    if total!=old['total'] and c.execute('SELECT 1 FROM dress_dues WHERE shop_id=? AND bride=?',(sid,bid)).fetchone():
        raise ValueError('Remove the payment plan before changing the total.')
    if paid!=old['paid'] or stage=='Cancelled':
        cancel_mail(c,sid,bid)


def reminders(c):
    from .trials import blocked
    day=today()
    if settings(c,'dress-reminder-day')==day.isoformat():
        return
    put(c,'dress-reminder-day',day.isoformat())
    for row in c.execute("""SELECT d.*,o.paid,u.email,s.name FROM dress_dues d JOIN bridal_orders o ON o.bride_id=d.bride
        JOIN users u ON u.id=d.bride JOIN shops s ON s.id=d.shop_id
        WHERE o.stage!='Cancelled' AND o.paid<d.threshold AND s.active=1 AND u.active=1 ORDER BY d.day"""):
        sid=row['shop_id']
        rules=policy(c,sid)
        offsets={'week':-7,'due':0,'late':3,'custom':rules.get('offset',0)}
        if (day-date.fromisoformat(row['day'])).days not in [offsets[k] for k in rules.get('reminders',[])] or blocked(c,sid):
            continue
        amount=money(min(row['part'],row['threshold']-row['paid']))
        queue(c,row['email'],'Dress payment reminder · '+row['name'],
              f"Your instalment of {amount} is due on {row['day']}. Please contact {row['name']} with any questions.",
              sid,row['bride'],category='dress-reminder')
