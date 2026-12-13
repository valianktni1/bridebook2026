"""Hosted Checkout for appointment fees only. No browser return can settle a visit."""
import hashlib,hmac,json,os,re
from urllib.parse import urlencode,urlsplit
from urllib.request import Request as ApiRequest,build_opener,HTTPRedirectHandler
from fastapi import APIRouter,HTTPException,Request
from fastapi.responses import HTMLResponse,RedirectResponse
from .store import transaction,connect,now,BASE
from .payments import VISITS,settle,access,money

router=APIRouter()


def account(sid):
    key=os.getenv('IVORY_STRIPE_KEY','')
    secret=os.getenv('IVORY_CONNECT_SECRET','')
    if key.startswith('sk_test_') and urlsplit(BASE).hostname=='bridebook.ivorydigital.uk':
        return None
    if key.startswith(('sk_live_', 'rk_live_')) and os.getenv('IVORY_STRIPE_LIVE')!='enabled':
        return None
    if not (key.startswith(('sk_test_', 'sk_live_', 'rk_live_')) and secret.startswith('whsec_')):
        return None
    try:
        mapping=json.loads(os.getenv('IVORY_CONNECT_ACCOUNTS','{}'))
        value=mapping.get(sid)
        if re.fullmatch('acct_[a-zA-Z0-9]+',value or '') and list(mapping.values()).count(value)==1:
            return value
    except (ValueError,AttributeError,TypeError):
        pass
    from .stripe_setup import record
    with connect() as c:
        row = record(c, sid)
    return row["account"] if row and row["ready"] else None


def visit(c,token):
    from .trials import blocked
    row=c.execute(VISITS+" JOIN shops s ON s.id=f.shop_id WHERE f.token=? AND s.active=1",(token,)).fetchone()
    if not row or not access(c,row['shop_id'])[0] or blocked(c,row['shop_id']):
        raise HTTPException(404)
    return row


@router.get('/pay/{token}')
def checkout_page(request:Request,token:str):
    from .main import public_token
    with connect() as c:
        f=visit(c,token)
    if f['paid']==f['amount']:
        return HTMLResponse('<p>Thank you. Payment received.</p>')
    if not account(f['shop_id']) or f['account']!=account(f['shop_id']):
        raise HTTPException(409,'Contact the boutique to arrange payment.')
    if f['status']!='requested' or f['method']=='offline':
        raise HTTPException(404)
    csrf=public_token(request.url.path)
    due=money(f['amount']-f['paid'])
    return HTMLResponse(f"""<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1">
    <title>Appointment fee</title><main style="max-width:28rem;margin:10vh auto;padding:24px;font:18px/1.6 system-ui">
    <h1>Appointment fee</h1><form method="post"><input type="hidden" name="csrf" value="{csrf}">
    <button style="background:#413348;color:white;padding:16px;font:inherit;border-radius:12px">Pay {due} with Stripe</button></form>
    <p>Already paid? Allow a minute for confirmation and refresh. Please contact the boutique if you need help.</p></main>""")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        return None


def create_session(f,acct):
    link=BASE+'/pay/'+f['token']
    values={'mode':'payment','payment_method_types[0]':'card','success_url':link,'cancel_url':link,
            'client_reference_id':f['visit'],'line_items[0][quantity]':1,'line_items[0][price_data][currency]':'gbp',
            'line_items[0][price_data][unit_amount]':f['amount']-f['paid'],
            'line_items[0][price_data][product_data][name]':'Appointment fee'}
    headers={'Stripe-Version':'2025-03-31.basil','Stripe-Account':acct,'Authorization':'Bearer '+os.environ['IVORY_STRIPE_KEY'],
             'Idempotency-Key':f"ivory-{f['visit']}-{f['revision']}"}
    req=ApiRequest('https://api.stripe.com/v1/checkout/sessions',urlencode(values).encode(),headers)
    try:
        with build_opener(NoRedirect).open(req,timeout=8) as response:
            data=json.load(response)
        if urlsplit(data['url']).scheme!='https' or urlsplit(data['url']).netloc!='checkout.stripe.com' or not data['id'].startswith('cs_'):
            raise ValueError()
        return data
    except (OSError,ValueError,KeyError,TypeError,AttributeError):
        raise HTTPException(503,'Checkout unavailable. Contact the boutique.') from None


@router.post('/pay/{token}')
async def start(request:Request,token:str):
    from .main import valid_token
    from starlette.concurrency import run_in_threadpool
    raw=await request.form()
    if not valid_token(raw.get('csrf',''),request.url.path):
        raise HTTPException(403)
    with connect() as c:
        f=visit(c,token)
        acct=account(f['shop_id'])
        if not acct or acct!=f['account'] or f['method']=='offline' or f['status']!='requested' or f['paid']>=f['amount']:
            raise HTTPException(409,'Please contact the boutique.')
        if f['session']:
            return RedirectResponse(f['checkout'],303)
    result=await run_in_threadpool(create_session,f,acct)
    with transaction() as c:
        current=visit(c,token)
        if current['revision']!=f['revision'] or current['status']!='requested':
            raise HTTPException(409,'Refresh your appointment.')
        if current['session']:
            return RedirectResponse(current['checkout'],303)
        c.execute('UPDATE booking_fees SET session=?,checkout=? WHERE visit=?',
                  (result['id'],result['url'],f['visit']))
    return RedirectResponse(result['url'],303)


@router.post('/stripe/connected')
async def webhook(request:Request):
    body=await request.body()
    secret=os.getenv('IVORY_CONNECT_SECRET','')
    fields=[part.split('=',1) for part in request.headers.get('stripe-signature','').split(',') if '=' in part]
    stamp=dict(fields).get('t','')
    if not secret.startswith('whsec_') or not re.fullmatch('[0-9]{1,12}',stamp) or abs(now()-int(stamp))>300:
        raise HTTPException(400)
    signature=hmac.new(secret.encode(),stamp.encode()+b'.'+body,hashlib.sha256).hexdigest()
    if not any(k=='v1' and hmac.compare_digest(v.encode(),signature.encode()) for k,v in fields):
        raise HTTPException(400)
    event=json.loads(body)
    if event.get('type') not in ('checkout.session.completed','checkout.session.expired'):
        return {'ok':True}
    obj=event['data']['object']
    with transaction() as c:
        f=c.execute(VISITS+" WHERE f.session=? AND f.session!=''",(obj['id'],)).fetchone()
        if not f:
            return {'ok':True}
        if event.get('account')!=f['account'] or obj.get('client_reference_id')!=f['visit'] or event.get('livemode')!=os.environ.get('IVORY_STRIPE_KEY','').startswith(('sk_live_', 'rk_live_')):
            raise HTTPException(400)
        if event['type']=='checkout.session.completed':
            if obj.get('currency')!='gbp' or obj.get('payment_status')!='paid' or obj.get('amount_total')!=f['amount']-f['paid']:
                raise HTTPException(400)
            settle(c,f,obj['amount_total'],'Stripe','stripe:'+obj['id'])
        c.execute("UPDATE booking_fees SET session='',checkout='',revision=revision+1 WHERE visit=?",(f['visit'],))
    return {'ok':True}
