"""Per-boutique offers. Never change a global price or an existing checkout."""
from fastapi import HTTPException
import re
from . import store

DEFAULT = {'standard': 2000, 'advanced': 4000}


def money(pence):
    return str(pence//100) if pence%100 == 0 else f'{pence/100:.2f}'


def offers(c, sid):
    return store.settings(c, 'plan-rates:'+sid, {})


def amounts(c, sid):
    custom = offers(c, sid)
    return {plan: custom.get(plan, {}).get('amount', amount) for plan, amount in DEFAULT.items()}


def labels(c, sid):
    return {plan: money(n) for plan,n in amounts(c,sid).items()}


def ensure_price(cfg, plan, amount):
    """Resolve or provision a reusable monthly rate only on explicit admin save."""
    from .boutique_billing import api, validate_price
    if not cfg:
        raise ValueError('Connect subscription billing before offering a new Stripe price.')
    base = api(cfg, 'prices/'+cfg['price'])
    validate_price(cfg, base)
    product = base.get('product')
    if not base.get('active') or not re.fullmatch('prod_[A-Za-z0-9_]+', product or ''):
        raise ValueError('Check the Ivory Bridal product in Stripe.')
    key = f"ivory_rate_{product}_{plan}_{amount}_{cfg['tax']}"
    found = api(cfg, 'prices', params={'lookup_keys[]':key,'limit':2})
    if found.get('has_more') or len(found['data']) > 1:
        raise ValueError('Check for duplicate Stripe prices.')
    if found['data']:
        price = found['data'][0]
    else:
        data = {'product':product, 'currency':'gbp', 'recurring[interval]':'month',
                'unit_amount':amount, 'lookup_key':key, 'nickname':'Ivory Bridal '+plan.title()}
        if cfg['tax']=='inclusive':
            data['tax_behavior']='inclusive'
        price = api(cfg,'prices',data=data,idem=key)
    if (not price.get('active') or price.get('lookup_key')!=key or price.get('product')!=product
            or not re.fullmatch('price_[A-Za-z0-9]+',price.get('id','')) or price['id']==cfg['price']):
        raise HTTPException(409,'No matching Stripe price. The offer has not changed.')
    validate_price(dict(cfg,price=price['id'],amount=amount),price)
    return dict(amount=amount,price=price['id'],live=cfg['live'],base=cfg['price'],product=product)


def configure(cfg, custom):
    if custom['base']!=cfg['price'] or custom['live']!=cfg['live']:
        raise HTTPException(409,'Please ask Mark to review your plan.')
    return dict(cfg,amount=custom['amount'],price=custom['price'],product=custom['product'])
