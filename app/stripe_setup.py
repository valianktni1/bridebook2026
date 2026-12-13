"""Stripe-hosted onboarding for boutique owners with payment access."""
import json
import os
import re
from urllib.parse import urlencode, urlsplit
from urllib.request import Request as ApiRequest, build_opener

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse
from starlette.concurrency import run_in_threadpool

from . import checkout
from .payments import authorised
from .store import BASE, connect, transaction

router = APIRouter()


def mode():
    key = os.getenv('IVORY_STRIPE_KEY', '')
    if not os.getenv('IVORY_CONNECT_SECRET', '').startswith('whsec_'):
        return None
    if key.startswith('sk_test_') and urlsplit(BASE).hostname != 'bridebook.ivorydigital.uk':
        return 'test'
    if key.startswith(('sk_live_', 'rk_live_')) and os.getenv('IVORY_STRIPE_LIVE') == 'enabled' and BASE.startswith('https://'):
        return 'live'
    return None


def stripe(path, values=None, idempotency=None):
    headers = {'Authorization': 'Bearer ' + os.environ['IVORY_STRIPE_KEY']}
    if idempotency:
        headers['Idempotency-Key'] = idempotency
    body = urlencode(values).encode() if values is not None else None
    request = ApiRequest('https://api.stripe.com/v1/' + path, body, headers)
    try:
        with build_opener(checkout.NoRedirect).open(request, timeout=8) as response:
            return json.load(response)
    except (OSError, ValueError):
        raise HTTPException(503, 'Stripe is unavailable. Please try again later.') from None


def record(c, sid):
    return c.execute('SELECT * FROM stripe_connections WHERE shop_id=? AND mode=?',
                     (sid, mode())).fetchone()


def owner_shop(request):
    with connect() as c:
        shop, _, _ = authorised(c, request)
    if not mode():
        raise HTTPException(503, 'Ivory Digital is still configuring Stripe for this environment.')
    return shop


def onboarding(shop):
    sid = shop['id']
    environment = mode()
    with connect() as c:
        row = record(c, sid)
    if row:
        account_id = row['account']
    else:
        if checkout.account(sid):
            raise HTTPException(409, 'This boutique already has a connected account.')
        data = stripe('accounts', {'controller[stripe_dashboard][type]': 'full',
                                    'controller[fees][payer]': 'account',
                                    'controller[losses][payments]': 'stripe'},
                      f'bridebook-connect-{environment}-{sid}')
        account_id = data.get('id', '')
        if not re.fullmatch(r'acct_[a-zA-Z0-9]+', account_id):
            raise HTTPException(502, 'Stripe returned an invalid account.')
        with transaction() as c:
            c.execute('INSERT INTO stripe_connections(shop_id,mode,account) VALUES(?,?,?) ON CONFLICT(shop_id,mode) DO NOTHING',
                      (sid, environment, account_id))
            account_id = record(c, sid)['account']
    root = BASE + '/shop/' + shop['slug'] + '/payments'
    data = stripe('account_links', {'account': account_id, 'type': 'account_onboarding',
                                     'return_url': root + '/stripe/return', 'refresh_url': root})
    link = data.get('url', '')
    if urlsplit(link).scheme != 'https' or urlsplit(link).netloc != 'connect.stripe.com':
        raise HTTPException(502, 'Stripe returned an invalid setup link.')
    return RedirectResponse(link, 303, headers={'Cache-Control': 'no-store'})


@router.post('/shop/{slug}/payments/stripe')
async def start(request: Request, slug: str):
    from .main import form
    await form(request)
    shop = owner_shop(request)
    return await run_in_threadpool(onboarding, shop)


@router.get('/shop/{slug}/payments/stripe/return')
def resume(request: Request, slug: str):
    shop = owner_shop(request)
    with connect() as c:
        row = record(c, shop['id'])
    if row:
        data = stripe('accounts/' + row['account'])
        ready = data.get('id') == row['account'] and data.get('charges_enabled') is True and data.get('payouts_enabled') is True
        with transaction() as c:
            c.execute('UPDATE stripe_connections SET ready=? WHERE shop_id=? AND mode=? AND account=?',
                      (ready, shop['id'], mode(), row['account']))
    return RedirectResponse('/shop/' + shop['slug'] + '/payments', 303)
