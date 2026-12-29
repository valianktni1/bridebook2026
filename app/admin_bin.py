"""Explicit admin-only removal of inactive boutiques. Never cancel a payment or contact a shop."""
from fastapi import HTTPException, Request
from . import store

# Independent of suspension. A binned boutique keeps its name, data and shop code
# until an administrator confirms permanent deletion in a separate request.
SCHEMA = """
CREATE TABLE IF NOT EXISTS admin_bin(
 shop TEXT PRIMARY KEY REFERENCES shops(id), previous_active INTEGER NOT NULL,
 removed INTEGER NOT NULL, revision TEXT NOT NULL);
CREATE TRIGGER IF NOT EXISTS bin_prevent_reactivation BEFORE UPDATE OF active ON shops
WHEN NEW.active=1 AND EXISTS (SELECT 1 FROM admin_bin WHERE shop=NEW.id)
BEGIN SELECT RAISE(ABORT,'Restore boutique first'); END;
CREATE TRIGGER IF NOT EXISTS bin_prevent_checkout BEFORE INSERT ON boutique_checkout
WHEN EXISTS (SELECT 1 FROM admin_bin WHERE shop=NEW.shop)
BEGIN SELECT RAISE(ABORT,'Restore boutique first'); END;
"""


def protections(c, permanent=False, sid=None):
    """Also run inside the write transaction. Never trust eligibility from a rendered page."""
    checks = [
        ("SELECT DISTINCT shop AS target FROM boutique_checkout", "A Stripe checkout or subscription is linked. Review it in Stripe first."),
        ("SELECT DISTINCT shop_id AS target FROM boutique_trials WHERE state='active'", "This boutique has continued access."),
        ("SELECT DISTINCT shop_id AS target FROM invoices WHERE status='issued'", "An invoice is outstanding."),
        ("SELECT DISTINCT shop_id AS target FROM booking_fees WHERE (session!='' OR paid>0)", "A booking fee or checkout is linked."),
        ("SELECT DISTINCT shop_id AS target FROM advanced_requests WHERE stage!='Declined' AND renewal IS NOT NULL", "A custom renewal is on file."),
        ("SELECT DISTINCT shop_id AS target FROM outbox WHERE status='sending'", "An email is being sent. Try again later."),
        ("SELECT DISTINCT shop_id AS target FROM users WHERE role='admin'", "An administrator is linked to this shop."),
    ]
    if permanent:
        checks += [
            ("SELECT DISTINCT shop_id AS target FROM users WHERE role='bride'", "Bride accounts are protected."),
            ("SELECT DISTINCT shop_id AS target FROM appointments", "Appointment records are protected."),
            ("SELECT DISTINCT shop_id AS target FROM waitlist", "Waiting list records are protected."),
            ("SELECT DISTINCT shop_id AS target FROM invoices", "Invoice records are protected."),
            ("SELECT DISTINCT shop_id AS target FROM stripe_connections", "A Stripe account is linked."),
            ("SELECT DISTINCT shop_id AS target FROM shop_payments", "Payment history is protected."),
            ("SELECT DISTINCT shop_id AS target FROM advanced_requests", "Advanced enquiry records are protected."),
            ("SELECT DISTINCT shop_id AS target FROM dresses", "The boutique has a dress collection."),
            ("SELECT DISTINCT shop_id AS target FROM inventory_items", "Stock records are protected."),
            ("SELECT DISTINCT shop_id AS target FROM trade_suppliers", "Supplier records are protected."),
        ]
    # One pass per check for the whole directory. The write path checks just the target.
    reasons = {}
    for sql,reason in checks:
        if sid is None:
            for row in c.execute(sql):
                reasons.setdefault(row[0], reason)
        elif c.execute(f'SELECT 1 FROM ({sql}) WHERE target=?',(sid,)).fetchone():
            return {sid:reason}
    return reasons


def purge(c, sid):
    """Only remove a dormant shop's own setup. Unexpected references roll everything back."""
    for table in ('pwa_inbox','pwa_devices','pwa_schedule','pwa_preferences'):
        c.execute(f'DELETE FROM {table} WHERE person IN (SELECT id FROM users WHERE shop_id=?)',(sid,))
    c.execute('DELETE FROM pwa_gate WHERE scope=?',(sid,))
    c.execute('DELETE FROM pwa_events WHERE shop=?',(sid,))
    c.execute('DELETE FROM trial_reminders WHERE shop=?',(sid,))
    for table in ('sessions','tokens'):
        c.execute(f'DELETE FROM {table} WHERE user_id IN (SELECT id FROM users WHERE shop_id=?)',(sid,))
    for table in ('outbox','boutique_trials','staff_time_off','staff_schedules','closures','types','users'):
        c.execute(f'DELETE FROM {table} WHERE shop_id=?',(sid,))
    for prefix in ('agreed-rate','admin-rev','plan-rates','trial-credit','hide-install','onboarding','brand','workflow','booking-form-reviewed','email-receipt','silhouettes',
                   'holiday-review','collection-preview','collection-job','collection-site','collection-designers','collection-sources'):
        c.execute('DELETE FROM settings WHERE key=?',(prefix+':'+sid,))
    c.execute('DELETE FROM admin_bin WHERE shop=?',(sid,))
    c.execute('DELETE FROM shops WHERE id=? AND active=0',(sid,))


async def manage(request: Request):
    from . import main
    main.require_admin(request)
    d = await main.form(request)
    action, sid = d.get('action'), d.get('shop_id','')
    if action not in ('bin','restore','delete') or d.get('confirm')!='on':
        raise ValueError('Choose and confirm a boutique action.')
    with store.transaction() as c:
        shop = c.execute('SELECT * FROM shops WHERE id=?',(sid,)).fetchone()
        if not shop:
            raise HTTPException(404,'Boutique not found.')
        old = c.execute('SELECT * FROM admin_bin WHERE shop=?',(sid,)).fetchone()
        if (shop['slug']!=d.get('slug') or (action=='bin' and old) or
            (action!='bin' and (not old or old['revision']!=d.get('revision') or shop['active']))):
            raise HTTPException(409,'This boutique has changed. Reload the list before continuing.')
        if action!='restore':
            reason=protections(c,action=='delete',sid).get(sid)
            if reason:
                raise HTTPException(409,reason)
        if action=='bin':
            c.execute('INSERT INTO admin_bin VALUES(?,?,?,?)',(sid,shop['active'],store.now(),store.uid()))
            c.execute('UPDATE shops SET active=0 WHERE id=?',(sid,))
            for table in ('sessions','tokens'):
                c.execute(f'DELETE FROM {table} WHERE user_id IN (SELECT id FROM users WHERE shop_id=?)',(sid,))
            c.execute("UPDATE outbox SET status='cancelled' WHERE shop_id=? AND status IN ('queued','failed')",(sid,))
            event='Moved boutique to bin'
        elif action=='restore':
            c.execute('DELETE FROM admin_bin WHERE shop=?',(sid,))
            c.execute('UPDATE shops SET active=? WHERE id=?',(old['previous_active'],sid))
            event='Restored boutique'
        else:
            if not shop['name'].strip() or d.get('name','').strip()!=shop['name'].strip():
                raise ValueError('Type the full boutique name exactly as shown to confirm deletion.')
            purge(c,sid)
            event='Permanently deleted unused boutique'
        store.audit(c,main.current(request),event,sid)
    destination='shops' if action=='restore' else 'bin'
    return main.redirect('/admin?tab='+destination+'&notice='+event.replace(' ','+'))
