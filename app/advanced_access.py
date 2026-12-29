"""One access decision for owner pages, stock, orders, public fees and reminders."""
from datetime import datetime, timezone
from . import store, boutique_rates

TRIAL = 'Advanced trial'
PAID = 'Stripe Advanced'
MANUAL = 'Inventory enabled'


def enquiry(c, sid):
    return c.execute("SELECT * FROM advanced_requests WHERE shop_id=? AND stage!='Declined'", (sid,)).fetchone()


def entitled(c, sid):
    row = enquiry(c, sid)
    if not row or row['stage'] not in (TRIAL, PAID, MANUAL):
        return None
    if row['stage'] == MANUAL:
        return row
    account = c.execute("""SELECT t.*, b.phase, b.paid_until, b.shop,b.live,b.price,a.ref,a.ref AS advanced FROM boutique_trials t
        JOIN shops s ON s.id=t.shop_id AND s.active=1
        LEFT JOIN boutique_checkout b ON b.shop=t.shop_id
        LEFT JOIN advanced_checkouts a ON a.ref=b.ref AND a.price=b.price
        WHERE t.shop_id=? AND NOT EXISTS (SELECT 1 FROM admin_bin WHERE shop=s.id)""", (sid,)).fetchone()
    if not account:
        return None
    if row['stage'] == TRIAL:
        return row if account['state']=='trial' and account['expires']>store.now() else None
    if (account['state']=='active' and account['ref']
            and account['monthly']==boutique_rates.agreement(c,account)['amount']
            and account['paid_until']>store.now() and account['phase'] in ('paid','attention')):
        return row


def trial_end(c, row):
    if not row or row['stage'] not in ('New', 'Contacted', TRIAL) or row['renewal']:
        return None
    trial = c.execute("""SELECT t.expires FROM boutique_trials t JOIN shops s ON s.id=t.shop_id
        WHERE s.id=? AND s.active=1 AND t.state='trial' AND t.expires>? AND t.monthly=2000
        AND NOT EXISTS (SELECT 1 FROM admin_bin WHERE shop=s.id)
        AND NOT EXISTS (SELECT 1 FROM boutique_checkout WHERE shop=s.id)
        AND EXISTS (SELECT 1 FROM users u WHERE u.shop_id=s.id AND u.role='owner' AND u.active=1)
        """, (row['shop_id'],store.now())).fetchone()
    return trial['expires'] if trial else None


def _enable(c, row, stage):
    key = 'advanced-guide:'+row['id']
    guide = store.settings(c,key,{})
    # Only retain the owner's published preferences on a seamless conversion.
    if row['stage'] != TRIAL:
        guide.pop('published',None)
    guide.update(enabled_payments=True,preview=True)
    store.put(c,key,guide)
    c.execute('UPDATE advanced_requests SET stage=?, revision=revision+1 WHERE id=?',(stage,row['id']))


def grant(c, row, deadline, actor=None):
    end = trial_end(c,row)
    if not end or str(end)!=str(deadline):
        raise ValueError('Check the active trial, owner and payment arrangements before granting access.')
    if row['stage'] != TRIAL:
        _enable(c,row,TRIAL)
        store.audit(c,actor,'Granted free Advanced access for the remaining trial',row['shop_id'])
    return end


def stop(c, row, actor):
    from .payments import outstanding
    sid = row['shop_id']
    if row['stage']!=TRIAL or outstanding(c,sid) or c.execute('SELECT 1 FROM boutique_checkout WHERE shop=?',(sid,)).fetchone():
        raise ValueError('Review existing checkout, booking fees and payment plans before ending access.')
    c.execute("UPDATE advanced_requests SET stage='Contacted',revision=revision+1 WHERE id=?",(row['id'],))
    c.execute("UPDATE outbox SET status='cancelled' WHERE shop_id=? AND category='dress-reminder' AND status IN ('queued','failed')",(sid,))
    key = 'advanced-guide:'+row['id']
    guide = store.settings(c,key,{})
    guide.update(enabled_payments=False,preview=False)
    guide.pop('published',None)
    if 'payments' in guide:
        guide['payments']['revision']+=1
    store.put(c,key,guide)
    store.audit(c,actor,'Ended free Advanced access, records retained',sid)


def activate_paid(c, sid):
    row = enquiry(c,sid)
    if not row:
        c.execute("""INSERT INTO advanced_requests(id,shop_id,name,email,contact,plan,created,stage)
            SELECT ?,s.id,s.name,t.email,'Owner checkout','Advanced subscription',?,'Contacted'
            FROM shops s JOIN boutique_trials t ON s.id=t.shop_id WHERE s.id=?""",(store.uid(),store.now(),sid))
        row = enquiry(c,sid)
    if row['stage'] not in ('New','Contacted',TRIAL) or row['renewal']:
        raise ValueError('Review this boutique’s existing agreement.')
    _enable(c,row,PAID)


def grant_requested(slug, owner_email):
    """NAS deployment helper. Only match an existing owner enquiry and live free trial."""
    with store.transaction() as c:
        row = c.execute("""SELECT r.* FROM advanced_requests r JOIN shops s ON r.shop_id=s.id
            JOIN boutique_trials t ON s.id=t.shop_id JOIN users u ON u.shop_id=s.id
            WHERE s.slug=? AND u.role='owner' AND u.active=1 AND u.email=? COLLATE NOCASE
            AND t.email=u.email AND r.email=u.email AND r.stage IN ('New','Contacted','Advanced trial')""",
            (slug,owner_email)).fetchone()
        end = trial_end(c,row)
        if not end or not row or row['contact']=='Admin quote':
            raise ValueError('No matching active trial and owner enquiry. Check Advanced enquiries in admin.')
        grant(c,row,end)
        if not entitled(c,row['shop_id']):
            raise ValueError('Access check failed. No changes made.')
        return end


if __name__=='__main__':
    import argparse
    parser = argparse.ArgumentParser(description='Grant free Advanced for the remainder of a requested trial.')
    parser.add_argument('slug')
    parser.add_argument('owner_email')
    parser.add_argument('--check-prices',action='store_true',help='Read both Stripe prices after the free grant.')
    args = parser.parse_args()
    try:
        expiry = grant_requested(args.slug,args.owner_email)
    except ValueError as exc:
        parser.error(str(exc))
    print('Advanced access verified until',datetime.fromtimestamp(expiry,timezone.utc).strftime('%d %b %Y %H:%M UTC'))
    print('No subscription or charge created.')
    if args.check_prices:
        from fastapi import HTTPException
        from . import boutique_billing as billing
        cfg = billing.config()
        if not cfg or not cfg['live'] or cfg['tax']!='off':
            parser.exit(1,'Trial active. Check live boutique billing settings before taking subscriptions.\n')
        try:
            billing.advanced_config(cfg)
        except (HTTPException,TypeError,AttributeError,ValueError,KeyError):
            parser.exit(1,'Trial active. The app could not verify both monthly prices with Stripe.\n')
        print('Live Stripe prices verified by the app. Standard £20 and Advanced £40 total per month.')
