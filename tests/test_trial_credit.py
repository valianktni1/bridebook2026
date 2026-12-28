"""One-off trial restart. No Stripe traffic and no customer fixtures."""
from datetime import datetime, timezone
import os
import subprocess
import sys
import pytest
from fastapi.testclient import TestClient
from app import main, store, trial_credit
from test_service import service, send, login, owner, P
from test_trials import activate

ADDRESS='trial@example.com'
DAY=86400


def setup_credit(client, schedule=True):
    shop=activate(client)
    user=owner(shop['slug'])
    since=store.now()-900
    with store.transaction() as db:
        db.execute('UPDATE boutique_trials SET started=started-?,expires=expires-?,reminded=1 WHERE shop_id=?',
                   (4*DAY,4*DAY,shop['id']))
        if schedule:
            assert trial_credit.schedule(db,shop['slug'],ADDRESS,since)=='waiting'
    return shop,user,since


def snapshot(shop):
    with store.connect() as db:
        trial=dict(db.execute('SELECT * FROM boutique_trials WHERE shop_id=?',(shop['id'],)).fetchone())
        return trial,store.settings(db,trial_credit.PREFIX+shop['id'])


def test_owner_only_once_after_success_and_reset(service):
    admin,_=service
    shop,user,since=setup_credit(admin)
    sid=shop['id']
    original,credit=snapshot(shop)
    with store.transaction() as db:
        db.execute("""INSERT INTO users (id,name,role,email,shop_id,password,created)
            VALUES ('stylist','Stylist','staff','staff@example.com',?,?,?)""",(sid,user['password'],store.now()))
        db.execute("INSERT INTO pwa_inbox(id,person) VALUES ('old',?)",(user['id'],))
        db.execute("INSERT INTO trial_reminders(shop,notice,deadline) VALUES (?,'old',?)",(sid,original['expires']))
        for category in ('trial-ending','trial-checkin','booking'):
            store.queue(db,ADDRESS,'Example','Test',sid,user['id'],category=category)
        token=store.invite(db,user).split('token=')[1]
    assert '30 days from the next owner sign-in' in admin.get('/admin?tab=shops').text
    with TestClient(main.app,base_url='https://testserver') as c:
        another=activate(c,'separate@example.com')
        unaffected=snapshot(another)
        assert login(c,'separate@example.com').status_code==303
        assert login(c,'staff@example.com').status_code==303
        assert send(c,'/login',dict(email=ADDRESS,password='wrong')).status_code==401
        assert send(c,'/activate',dict(token=token,password=P,confirm=P),'/activate?token='+token).status_code==303
        assert snapshot(shop)==(original,credit)
        start=store.now()
        assert send(c,'/shop/'+shop['slug'],dict(email=ADDRESS,password=P)).status_code==303
        changed,record=snapshot(shop)
        assert record['state']=='applied' and start<=record['applied']<=store.now()
        assert changed['expires']==record['applied']+30*DAY and not changed['reminded']
        assert original['started']==changed['started']
        assert login(c,ADDRESS).status_code==303
        with store.transaction() as db:
            assert trial_credit.schedule(db,shop['slug'],ADDRESS,since)=='applied'
            assert db.execute("SELECT COUNT(*) FROM audit WHERE action='Granted 30 days from owner sign-in'").fetchone()[0]==1
            assert not db.execute("SELECT id FROM pwa_inbox WHERE id='old'").fetchone()
            assert db.execute("SELECT count(*) FROM outbox WHERE subject='Example' AND status='cancelled'").fetchone()[0]==2
            assert db.execute("SELECT status FROM outbox WHERE subject='Example' AND category='booking'").fetchone()[0]=='queued'
        assert snapshot(shop)==(changed,record)
        assert snapshot(another)==unaffected
    assert '30 days from sign-in' in admin.get('/admin?tab=shops').text


def test_already_returned_since_support_uses_first_sign_in(service):
    admin,folder=service
    shop,user,since=setup_credit(admin,False)
    with store.transaction() as db:
        for stamp in (since-600,since+120,since+240):
            db.execute("INSERT INTO audit(actor,shop_id,action,created) VALUES (?,?,'Signed in',?)",
                       (user['id'],shop['id'],stamp))
    cutoff=datetime.fromtimestamp(since,timezone.utc).strftime('%Y-%m-%dT%H:%MZ')
    for _ in range(2):
        run=subprocess.run([sys.executable,'-m','app.trial_credit',shop['slug'],ADDRESS,'--since',cutoff],
                           env=dict(os.environ,DATA_DIR=str(folder)),capture_output=True,text=True,check=True)
        assert 'already applied' in run.stdout
        assert snapshot(shop)[0]['expires']==since+120+30*DAY


@pytest.mark.parametrize('change',[
    "UPDATE boutique_trials SET state='paused'",
    "UPDATE boutique_trials SET state='active'",
    "UPDATE boutique_trials SET requested=1",
    "UPDATE boutique_trials SET expires=expires+86400",
    "INSERT INTO boutique_checkout(shop,phase) SELECT shop_id,'scheduled' FROM boutique_trials"
])
def test_changed_arrangements_do_not_get_overwritten(service,change):
    admin,_=service
    shop,user,since=setup_credit(admin)
    with store.transaction() as db:
        db.execute(change)
    original,_=snapshot(shop)
    with store.transaction() as db:
        trial_credit.on_sign_in(db,user,store.now())
    current,record=snapshot(shop)
    assert current==original and record['state']=='review'


def test_mismatched_owner_boutique_and_cutoff_cannot_schedule(service):
    admin,_=service
    shop,user,since=setup_credit(admin,False)
    with store.transaction() as db:
        for slug,email,start in [('willow',ADDRESS,since),(shop['slug'],'willow@example.com',since),
                                 (shop['slug'],ADDRESS,store.now()+86400),(shop['slug'],ADDRESS,since-30*DAY)]:
            with pytest.raises(ValueError):
                trial_credit.schedule(db,slug,email,start)
        db.execute("UPDATE boutique_trials SET state='active'")
        with pytest.raises(ValueError):
            trial_credit.schedule(db,shop['slug'],ADDRESS,since)
    assert snapshot(shop)[1] is None
