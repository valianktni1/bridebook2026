"""A private, one-off concession tied to an existing trial owner.

Run inside the deployed container. A repeat command cannot award extra time.
No customer identifiers are stored in the source tree.
"""
from datetime import datetime, timezone
from . import store

DURATION = 30 * 86400
PREFIX = 'trial-credit:'


def eligible(c, sid, owner):
    return c.execute("""
        SELECT t.* FROM boutique_trials t JOIN shops s ON s.id=t.shop_id
        JOIN users u ON u.shop_id=s.id AND u.email=t.email
        WHERE s.id=? AND u.id=? AND u.active=1 AND u.role='owner'
          AND s.active=1 AND t.state='trial' AND t.monthly=2000 AND t.requested=0
          AND NOT EXISTS(SELECT 1 FROM admin_bin WHERE shop=s.id)
          AND NOT EXISTS(SELECT 1 FROM boutique_checkout WHERE shop=s.id)
          AND NOT EXISTS(SELECT 1 FROM advanced_requests
                         WHERE shop_id=s.id AND stage!='Declined' AND renewal IS NOT NULL)
        """,(sid,owner)).fetchone()


def on_sign_in(c, user, stamp):
    """Shares the session transaction. Never called for automatic signup or reset."""
    if user['role'] != 'owner':
        return
    sid = user['shop_id']
    key = PREFIX + sid
    credit = store.settings(c,key)
    if not credit or credit['owner'] != user['id'] or credit['state'] != 'waiting':
        return
    trial = eligible(c,sid,user['id'])
    if not trial or trial['started'] != credit['original'] or trial['expires'] != credit['deadline']:
        store.put(c,key,dict(credit,state='review'))
        store.audit(c,None,'Trial restart skipped after account or billing changes',sid)
        return
    end = max(trial['expires'],stamp+DURATION)
    # Keep the original signup timestamp in the history. Rebase the reminder dates.
    c.execute("UPDATE boutique_trials SET expires=?,reminded=0,updated=? WHERE shop_id=?",
              (end,store.now(),sid))
    c.execute("""UPDATE outbox SET status='cancelled' WHERE shop_id=?
              AND category IN ('trial-checkin','trial-ending') AND status IN ('queued','failed')""",(sid,))
    c.execute("""DELETE FROM pwa_inbox WHERE id IN
              (SELECT notice FROM trial_reminders WHERE shop=? AND deadline!=?)""",(sid,end))
    c.execute("UPDATE trial_reminders SET channel='closed' WHERE shop=? AND deadline!=?",(sid,end))
    store.put(c,key,dict(credit,state='applied',applied=stamp,end=end))
    store.audit(c,None,'Granted 30 days from owner sign-in',sid)


def schedule(c, slug, address, since):
    matches=c.execute("""SELECT u.* FROM users u JOIN shops s ON s.id=u.shop_id
        WHERE s.slug=? AND u.email=? AND u.role='owner'""",(slug,address)).fetchall()
    if len(matches)!=1 or since>store.now():
        raise ValueError('Check the shop, owner and start time. No trial change made.')
    user=matches[0]
    sid=user['shop_id']
    key=PREFIX+sid
    credit=store.settings(c,key)
    if credit:
        if credit['owner']!=user['id']:
            raise ValueError('A different owner is already recorded. Review the trial.')
        return credit['state']
    trial=eligible(c,sid,user['id'])
    if not trial or since<trial['started']:
        raise ValueError('Check the trial and any payment arrangements. No trial change made.')
    store.put(c,key,dict(owner=user['id'],state='waiting',original=trial['started'],deadline=trial['expires']))
    store.audit(c,None,'Scheduled 30 days from next owner sign-in',sid)
    # The owner may already have returned between the support request and deployment.
    first=c.execute("""SELECT MIN(created) FROM audit WHERE actor=? AND shop_id=?
                    AND action='Signed in' AND created>=?""",(user['id'],sid,since)).fetchone()[0]
    if first is not None:
        on_sign_in(c,user,first)
    return store.settings(c,key)['state']


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('shop_code')
    parser.add_argument('owner_email')
    parser.add_argument('--since',required=True,help='UTC cutoff, e.g. 2026-12-01T08:15Z')
    args=parser.parse_args()
    try:
        since=int(datetime.strptime(args.since,'%Y-%m-%dT%H:%MZ').replace(tzinfo=timezone.utc).timestamp())
        with store.transaction() as db:
            state=schedule(db,args.shop_code,args.owner_email.strip().lower(),since)
    except ValueError as exc:
        raise SystemExit(str(exc))
    if state=='review':
        raise SystemExit('Review this trial in the admin panel. No extra time applied.')
    print('30 days from owner sign-in · '+('already applied' if state=='applied' else 'waiting for sign-in'))
