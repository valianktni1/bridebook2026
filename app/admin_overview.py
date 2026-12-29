"""Platform-only summaries based on the app's last reconciled records. No Stripe writes."""
import re
from datetime import datetime
from .booking import TZ
from . import store, admin_bin, boutique_rates as rates
from .trial_reminders import WINDOW

DAY = 86400
FILTERS = {
    'all': 'All boutiques', 'attention': 'Needs attention', 'trial': 'Free trials',
    'ending': 'Ending within 3 days', 'expired': 'Expired trials', 'scheduled': 'First payment scheduled',
    'paid': 'Stripe paid', 'renewing': 'Renewing within 7 days', 'review': 'Check payment',
    'requested': 'Continuation requested', 'manual': 'Manual access', 'paused': 'Paused or suspended',
    'quiet': 'No brides or bookings', 'setup': 'Setup unfinished',
}


def describe(shop, t, bill, usage, stamp):
    """Keep access, free trials and payment evidence independent."""
    flags = {'all'}
    paused = not shop['active'] or (t and t['state'] == 'paused')
    if paused:
        flags.add('paused')
    if not usage['setup'].get('complete') and not paused:
        flags.add('setup')
    if usage.get('visits') == 0 and shop['brides'] == 0:
        flags.add('quiet')
    phase = t['phase'] if t else ''
    until = t['paid_until'] if t else 0
    end = t['expires'] if t else 0
    date, caption, rank, tone = 0, '', 8, 'plain'
    label, hint = 'Manual access', 'No self-service trial'
    url = ''
    if bill and bill['subscription'] and re.fullmatch(r'sub_[a-zA-Z0-9]+', bill['subscription']):
        url = 'https://dashboard.stripe.com/' + ('' if bill['live'] else 'test/') + 'subscriptions/' + bill['subscription']
    if t and t['state'] == 'trial' and not paused:
        if end > stamp:
            flags.add('trial')
        elif t['expired']:
            flags.add('expired')
    # A test checkout, manual activation, or an old paid-through date never
    # contributes to the current monthly figure.
    if phase in ('attention', 'review') or (phase == 'paid' and until <= stamp) or (
            phase == 'scheduled' and end + 7200 <= stamp):
        label, tone, rank = 'Check payment', 'alert', 0
        hint = 'Review in Stripe before changing access'
        flags.add('review')
        if until:
            date, caption = until, 'Last paid to'
        elif end:
            date, caption = end, 'Trial end'
    elif phase == 'paid':
        date, caption = until, 'Paid to'
        advanced=t.get('selected_plan')=='advanced'
        if bill and bill['live'] and url and t['monthly']==t.get('amounts', rates.DEFAULT)['advanced' if advanced else 'standard']:
            label, tone, hint, rank = 'Stripe paid', 'paid', '£'+rates.money(t['monthly'])+' monthly'+(' · Advanced' if advanced else ''), 6
            flags.add('paid')
            if until <= stamp + 7*DAY:
                flags.add('renewing')
                rank = 4
        else:
            label, hint = 'Check plan', 'Excluded from live monthly total'
            rank = 0
            flags.add('review')
    elif phase == 'scheduled':
        date, caption, tone, rank = end, 'First payment', 'scheduled', 5
        label = 'Card set up' if end > stamp else 'Awaiting payment'
        hint = 'First payment unconfirmed'
        flags.add('scheduled')
    elif paused:
        label, hint = 'Access paused', 'Review access before resuming'
    elif not t or t['state'] == 'active':
        flags.add('manual')
        if t:
            hint = 'Continued manually'
    else:
        date, caption, rank = end, 'Trial ends', 7
        label, hint, tone = 'Free trial', 'No payment arranged', 'trial'
        if phase in ('open','creating'):
            hint = 'Checkout started' if phase == 'open' else 'Preparing checkout'
        if end <= stamp:
            caption, label, tone, rank = 'Ended', 'Trial expired', 'alert', 2
        elif end <= stamp + WINDOW:
            label, tone, rank = 'Ending soon', 'due', 3
            flags.add('ending')
        if t['requested']:
            flags.add('requested')
            rank, hint = 1, 'Continuation requested'
        elif t['custom']:
            hint = 'Custom renewal on file'
    if paused:
        label = label if phase else ('Suspended' if not shop['active'] else 'Paused')
        hint = 'Shop suspended' if not shop['active'] else 'Access paused'
        if phase:
            rank = 0
            flags.add('review')
    if flags & {'review','requested','expired','ending'}:
        flags.add('attention')
    return dict(shop=shop, trial=t, flags=sorted(flags), label=label, hint=hint, tone=tone,
                date=date, caption=caption, stripe_url=url, rank=rank, usage=usage)


def overview(c, shops, trials, adoption, tab, query, config):
    stamp = store.now()
    by_shop = {t['shop_id']: t for t in trials}
    billing = {r['shop']: r for r in c.execute('SELECT shop, subscription, live FROM boutique_checkout')}
    rows = [describe(s, by_shop.get(s['id']), billing.get(s['id']), adoption[s['id']], stamp)
            for s in shops if tab != 'trials' or s['id'] in by_shop]
    if tab!='bin':
        from .advanced_access import entitled
        for row in rows:
            shop,t=row['shop'],row['trial']
            row['advanced_on']=bool(shop['active'] and not (t and t['expired']) and entitled(c,shop['id']))
    if tab=='bin':
        removed={r['shop']:r for r in c.execute('SELECT * FROM admin_bin')}
        for row in rows:
            row['removal']=removed[row['shop']['id']]
        rows.sort(key=lambda row: -row['removal']['removed'])
    elif tab != 'shops':
        rows.sort(key=lambda row: (row['rank'], row['date'], row['shop']['name'].casefold()))
    protections = admin_bin.protections(c,tab=='bin')
    for row in rows:
        row['protected']=protections.get(row['shop']['id'],'')
    counts = {key: sum(key in row['flags'] for row in rows) for key in FILTERS}
    selected = query.get('filter', 'all')
    if selected not in FILTERS or tab=='bin':
        selected = 'all'
    return dict(rows=rows, counts=counts, filters=FILTERS, selected=selected,
                monthly=rates.money(sum(r['trial']['monthly'] for r in rows if 'paid' in r['flags'])), date=datetime.fromtimestamp(stamp,TZ).strftime('%A %-d %B %Y'),
                stripe='Live' if config and config['live'] else 'Test' if config else 'Off',
                tax=config['tax'] if config else '')
