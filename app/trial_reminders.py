"""One owner reminder per trial deadline. All scheduling runs in the mail transaction."""
from datetime import datetime
import math
from . import alerts, store
from .booking import TZ

WINDOW = 3 * 86400
SCHEMA = """
CREATE TABLE IF NOT EXISTS trial_installs(
 endpoint TEXT PRIMARY KEY REFERENCES pwa_devices(endpoint) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS trial_reminders(
 shop TEXT, deadline INTEGER, owner TEXT, notice TEXT UNIQUE, created INTEGER,
 channel TEXT, mail TEXT, PRIMARY KEY(shop,deadline));
CREATE TABLE IF NOT EXISTS boutique_checkout(
 shop TEXT PRIMARY KEY, deadline INTEGER, ref TEXT UNIQUE, price TEXT, live INTEGER,
 session TEXT UNIQUE, subscription TEXT UNIQUE, phase TEXT, created INTEGER,
 next_check INTEGER, paid_until INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS advanced_checkouts(
 ref TEXT PRIMARY KEY REFERENCES boutique_checkout(ref) ON DELETE CASCADE, price TEXT NOT NULL);
"""

def heading(deadline, stamp):
    seconds = deadline - stamp
    if seconds <= 0:
        return 'Your free trial has ended'
    if seconds < 86400:
        return 'Your trial ends in less than a day'
    days = math.ceil(seconds / 86400)
    return f"Your trial ends in {days} {'day' if days == 1 else 'days'}"

# Scope delivery to the original owner, never another shop with the same contact.
DUE = """
SELECT t.shop_id,t.email,t.expires,s.slug,u.id AS owner,u.name
FROM boutique_trials t JOIN shops s ON s.id=t.shop_id
JOIN users u ON u.shop_id=s.id AND u.email=t.email AND u.role='owner'
WHERE t.state='trial' AND s.active=1 AND u.active=1 AND t.monthly=2000
AND NOT EXISTS (SELECT 1 FROM advanced_requests a WHERE a.shop_id=t.shop_id
 AND a.renewal IS NOT NULL AND a.stage!='Declined')
AND t.expires>? AND t.expires<=?
AND NOT EXISTS (SELECT 1 FROM boutique_checkout b WHERE b.shop=t.shop_id
 AND b.phase IN ('scheduled','paid','review','attention'))
"""

def email(c,row,stamp):
    deadline = datetime.fromtimestamp(row['expires'],TZ).strftime('%-d %B %Y at %H:%M UK time')
    subject = heading(row['expires'],stamp)
    url = f"{store.BASE}/shop/{row['slug']}/trial"
    from .boutique_billing import config
    from .boutique_rates import labels
    prices=labels(c,row['shop_id'])
    action = ("Set up monthly payments securely with Stripe. Your first payment is due when your trial ends."
              if config() else "You can ask me to arrange continued access.")
    body = (f"Hi {row['name']},\n\nI hope you’re enjoying Ivory Bridal. Your free trial ends on {deadline}.\n\n"
            f"If you’d like to keep taking bookings and using your diary, Standard is £{prices['standard']} a month. "
            f"Advanced includes Standard, stock, orders and payment tools for £{prices['advanced']} a month in total. "
            f"{action} Sign in as the boutique owner to review your plan here.\n\n"
            f"{url}\n\nThere’s no charge unless you choose to subscribe. If you do nothing, new online bookings "
            "and editing will pause when the trial ends. Your existing appointments stay in place and you can "
            "still view and export your records.\n\nIf you’d like a hand, just reply and I’ll help.\n\nMark\nIvory Digital")
    store.queue(c,row['email'],subject+' · Ivory Bridal',body,row['shop_id'],row['owner'],category='trial-ending')
    return c.execute('SELECT id FROM outbox WHERE rowid=last_insert_rowid()').fetchone()[0]

def tick(c,stamp):
    args = (stamp,stamp+WINDOW)
    # Drop stale queued messages immediately, including after an extension or a changed owner.
    for old in c.execute(f"""SELECT r.* FROM trial_reminders r
         LEFT JOIN ({DUE}) q ON q.shop_id=r.shop AND q.expires=r.deadline AND q.owner=r.owner
         WHERE q.shop_id IS NULL AND r.channel!='closed'""",args).fetchall():
        c.execute("UPDATE outbox SET status='cancelled' WHERE id=? AND status IN ('queued','failed')",(old['mail'],))
        c.execute('DELETE FROM pwa_inbox WHERE id=?',(old['notice'],))
        c.execute("UPDATE trial_reminders SET channel='closed' WHERE shop=? AND deadline=?",(old['shop'],old['deadline']))
    for row in c.execute(DUE,args).fetchall():
        sid,deadline,person = row['shop_id'],row['expires'],row['owner']
        old = c.execute('SELECT * FROM trial_reminders WHERE shop=? AND deadline=?',(sid,deadline)).fetchone()
        if old and old['channel']!='waiting':
            continue
        if not old:
            notice = store.uid()
            user = dict(id=person,shop_id=sid,role='owner')
            pref = alerts.options(c,user)
            if alerts.enabled(c,sid) and 'trial' in pref['topics']:
                date = datetime.fromtimestamp(deadline,TZ).strftime('%-d %B at %H:%M UK time')
                c.execute("INSERT INTO pwa_inbox VALUES(?,?,'trial','trial',?,?,?,0)",
                          (notice,person,str(deadline),f'Ends {date} · Review your monthly plan',stamp))
                if not alerts.quiet(pref,datetime.fromtimestamp(stamp,TZ)):
                    c.execute("""INSERT INTO pwa_delivery(notice,endpoint,due)
                        SELECT ?,d.endpoint,? FROM pwa_devices d JOIN trial_installs a ON a.endpoint=d.endpoint
                        JOIN sessions s ON s.token=d.session AND s.user_id=d.person
                        WHERE d.person=? AND s.expires>?""",(notice,stamp,person,stamp))
            c.execute("INSERT INTO trial_reminders VALUES(?,?,?,?,?,'waiting',NULL)",(sid,deadline,person,notice,stamp))
        else:
            notice = old['notice']
        if c.execute('SELECT 1 FROM pwa_inbox WHERE id=? AND seen=1',(notice,)).fetchone():
            c.execute("UPDATE trial_reminders SET channel='read' WHERE notice=?",(notice,))
        elif (not old or stamp-old['created']<600) and c.execute('SELECT 1 FROM pwa_delivery WHERE notice=?',(notice,)).fetchone():
            continue
        else:
            c.execute('DELETE FROM pwa_delivery WHERE notice=?',(notice,))
            message = email(c,row,stamp)
            c.execute("UPDATE trial_reminders SET channel='email',mail=? WHERE notice=?",(message,notice))
