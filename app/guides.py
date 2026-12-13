"""Optional owner guidance. Payment preferences are drafts, never operational rules."""
from fastapi import APIRouter, HTTPException, Request
from .store import audit, connect, put, settings, transaction
from .advanced import pence

router = APIRouter()
STOCK = (
    ('Start with one item', 'Add a dress or accessory. Give each size and colour a unique stock code, then set the number on hand and the low-stock alert.', '/inventory?new=1', 'Add an item'),
    ('Try a label', 'Open a stock item and choose Print labels. Print one copy at actual size. Use a QR code for longer stock codes.', '/inventory', 'Choose an item'),
    ('Test your camera', 'Choose Scan barcode or QR. Allow camera access and centre the label. Check that the correct item appears. Searching does not change stock.', '/inventory', 'Test a scan'),
    ('Add your suppliers', 'Save the contact details for a designer you order from. You can skip this if you only sell from stock.', '/orders?directory=1', 'Open suppliers'),
    ('Understand your first sale', 'Choose a customer and review the order screen. Only save a genuine sale. Saving deducts in-store items immediately, even on a supplier order. Cancelling returns them.', '/orders', 'Explore orders'),
)
PAY = ('How would you like to take payments?', 'Do you charge for appointments?',
       'How do you take dress deposits?', 'When would reminders help?', 'Review your preferences')
METHODS = {'later':'Decide later','offline':'Cash or bank transfer','online':'Online through Stripe','both':'Online and offline'}
FEES = {'free':'All appointments are free','some':'Set a fee by appointment type','all':'One fee for every appointment'}
DEPOSITS = {'none':'No deposit','fixed':'Fixed amount','percent':'Percentage','individual':'Decide for each order'}
TIMES = {'week':'7 days before','due':'On the due date','late':'3 days overdue','custom':'Custom timing'}


def state(c, ident):
    return settings(c, 'advanced-guide:'+ident, {})


def progress(c, ident):
    data=state(c,ident)
    return dict(preview=data.get('preview',False),payments_access=data.get('enabled_payments',False),
        charging=data.get('published',{}).get('fee','free')!='free',version=data.get('payments',{}).get('revision',0), **{
        k:dict(count=len(d.get('done',[])),step=d.get('step',1),paused=d.get('paused',False))
        for k in ('stock','payments') for d in [data.get(k,{})]})


@router.post('/admin/advanced/preview')
async def toggle(request:Request):
    from . import main
    main.require_admin(request)
    data=await main.form(request)
    with transaction() as c:
        row=c.execute("SELECT * FROM advanced_requests WHERE id=? AND stage='Inventory enabled'",(data.get('id'),)).fetchone()
        if not row or str(row['revision'])!=data.get('revision'):
            raise HTTPException(409,'Reload the Advanced account.')
        guide=state(c,row['id'])
        if data.get('preview') not in ('yes','no'):
            raise HTTPException(400)
        if guide.get('enabled_payments'):
            raise ValueError('Manage payment access from Advanced enquiries.')
        guide['preview']=data['preview']=='yes'
        if 'payments' in guide:
            guide['payments']['revision']+=1
        put(c,'advanced-guide:'+row['id'],guide)
        c.execute('UPDATE advanced_requests SET revision=revision+1 WHERE id=?',(row['id'],))
        audit(c,main.current(request),'Payment setup preview '+('shown' if guide['preview'] else 'hidden'),row['shop_id'])
    return main.redirect('/admin/advanced?saved=1')


def load(c, request, module):
    from .inventory import owner
    shop=owner(request,c)
    sid=shop['id']
    ident=c.execute("SELECT id FROM advanced_requests WHERE shop_id=? AND stage='Inventory enabled'",(sid,)).fetchone()[0]
    guide=state(c,ident)
    if module!='stock' and not (module=='payments' and guide.get('preview')):
        raise HTTPException(403)
    draft=guide.setdefault(module,dict(step=1,done=[],revision=0))
    types=c.execute('SELECT id,name FROM types WHERE shop_id=? AND active=1 ORDER BY name,id',(sid,)).fetchall()
    return shop,ident,guide,draft,types


@router.get('/shop/{slug}/guide/{module}')
def show(request:Request,slug:str,module:str,step:int=0):
    from . import main
    with connect() as c:
        shop,_,_,d,types=load(c,request,module)
    if module=='payments' and step==0 and d['step']==5 and d.get('fee')=='some' and set(d['amounts'])!={t['id'] for t in types}:
        return main.redirect(f'/shop/{slug}/guide/payments?check=types&step=2')
    if not 0<=step<=5:
        raise HTTPException(404)
    step=step or d['step']
    return main.render(request,'guide.html',shop=shop,tab='guide',module=module,d=d,step=step,
        types=types,stock=STOCK,pay=PAY,methods=METHODS,fees=FEES,deposits=DEPOSITS,times=TIMES,
        error=request.query_params.get('check'),tested=request.query_params.get('tested')=='1')


def preferences(step,d,data,types):
    def option(key,choices):
        if data.get(key) not in choices:
            raise ValueError('Choose one of the options.')
        return data[key]
    def price(key):
        value=pence(data.get(key,'') or '0')
        if not value:
            raise ValueError('Enter an amount above zero.')
        return value
    if step==1:
        d['method']=option('method',METHODS)
    if step==2:
        mode=option('fee',FEES)
        amounts={}
        if mode=='some':
            amounts={t['id']:pence(data.get('fee_'+t['id']) or '0') for t in types}
            if not any(amounts.values()):
                raise ValueError('Enter a fee for at least one appointment or choose free appointments.')
        d.update(fee=mode,amounts=amounts,flat=price('flat') if mode=='all' else 0,
                 credit=mode!='free' and data.get('credit')=='yes')
    if step==3:
        kind=option('deposit',DEPOSITS)
        value=price('amount') if kind in ('fixed','percent') else 0
        if kind=='percent' and value>10000:
            raise ValueError('The percentage cannot exceed 100%.')
        d.update(deposit=kind,amount=value)
    if step==4:
        chosen=[k for k in TIMES if data.get(k)=='yes']
        offset=0
        if 'custom' in chosen:
            days=data.get('reminder_days','')
            if len(days)>3 or not days.isdecimal() or not 1<=int(days)<=365:
                raise ValueError('Choose between 1 and 365 days.')
            offset=int(days)*(-1 if option('when',('before','after'))=='before' else 1)
            if (offset==-7 and 'week' in chosen) or (offset==3 and 'late' in chosen):
                raise ValueError('That reminder is already selected.')
        d.update(reminders=chosen,offset=offset)


@router.post('/shop/{slug}/guide/{module}')
async def save(request:Request,slug:str,module:str):
    from . import main
    data=await main.form(request)
    action=data.get('action')
    if data.get('step') not in ('1','2','3','4','5') or action not in ('next','pause','back','test','finish','later'):
        raise HTTPException(400)
    step=int(data['step'])
    path=f'/shop/{slug}/guide/{module}'
    with transaction() as c:
        shop,ident,guide,d,types=load(c,request,module)
        if str(d['revision'])!=data.get('revision'):
            raise HTTPException(409,'This setup changed in another window. Reload before continuing.')
        if (action in ('finish','test') and step!=5) or (action=='next' and step==5):
            raise HTTPException(400)
        if module=='payments' and action!='later':
            updated=d.copy()
            try:
                preferences(step,updated,data,types)
            except ValueError:
                if action!='back':
                    raise
                updated=d.copy()
            changed=updated!=d
            d.update(updated)
            if changed and step<5 and 5 in d['done']:
                d['done'].remove(5)
        if action in ('next','finish') and step not in d['done']:
            if step==5 and not all(i in d['done'] for i in range(1,5)):
                return main.redirect(path+'?check=missing&step='+str(next(i for i in range(1,5) if i not in d['done'])))
            d['done'].append(step)
        if module=='payments' and step==5 and action in ('test','finish'):
            if not all(i in d['done'] for i in range(1,5)):
                raise ValueError('Complete steps 1 to 4 first.')
            if d['fee']=='some' and set(d['amounts'])!={t['id'] for t in types}:
                return main.redirect(path+'?check=types&step=2')
        d.update(revision=d['revision']+1,paused=action in ('pause','later'),
                 step=max(1,min(5,step+{'next':1,'back':-1}.get(action,0))))
        if action=='next' and data.get('review')=='yes' and all(i in d['done'] for i in range(1,5)):
            d['step']=5
        put(c,'advanced-guide:'+ident,guide)
        if action=='finish':
            audit(c,request.state.user,'Completed '+module+' guide',shop['id'])
    if action=='finish' and module=='payments' and guide.get('enabled_payments'):
        return main.redirect(f'/shop/{slug}/payments?review=1')
    if action in ('pause','later','finish'):
        return main.redirect(f'/shop/{slug}?tab=overview&guide={module}&result={action}')
    return main.redirect(path+('?tested=1' if action=='test' else ''))
