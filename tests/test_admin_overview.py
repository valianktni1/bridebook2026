"""Trial payments, reversible removal and multi-tenant deletion safeguards."""
import pytest
from test_service import service, send, owner, make_booking, login, set_password, TestClient
from test_trials import activate
from app import main, store, admin_overview as panel

PATH='/admin/shop-removal'

def action(c, shop, kind='bin', **extra):
    values=dict(action=kind,shop_id=shop['id'],slug=shop['slug'],confirm='on',name=shop['name'])
    return send(c,PATH,{**values,**extra},'/admin?tab=bin')

def revision(shop):
    with store.connect() as db:
        return db.execute('SELECT revision FROM admin_bin WHERE shop=?',(shop['id'],)).fetchone()[0]

def link(db,shop,phase,live=True):
    db.execute('''INSERT INTO boutique_checkout(shop,ref,phase,price,subscription,live,paid_until)
        VALUES(?,?,?,?,?,?,?)''',(shop['id'],store.uid(),phase,'price_fixture',
        'sub_Fixture'+shop['id'] if phase not in ('open','creating') else None,int(live),store.now()+86400))

def test_home_separates_billing_and_access(service):
    c,_=service
    trial=activate(c)
    with store.transaction() as db:
        db.execute('UPDATE boutique_trials SET expires=?',(store.now()+7200,))
    page=c.get('/admin').text
    assert 'Ending soon' in page and 'Copy plan link' in page and '£0' in page
    assert 'Your first boutique' not in page and 'stripe.com/subscriptions/' not in page
    with store.transaction() as db:
        link(db,trial,'scheduled')
    page=c.get('/admin?tab=trials').text
    assert 'First payment unconfirmed' in page and '£0' in page and 'Copy plan link' not in page
    assert 'https://dashboard.stripe.com/subscriptions/sub_Fixture' in page
    with store.transaction() as db:
        db.execute("UPDATE boutique_trials SET state='active'")
        db.execute("UPDATE boutique_checkout SET phase='paid'")
    page=c.get('/admin').text
    assert '<strong>£20</strong>' in page and '1 paid shop' in page
    assert 'Stripe paid' in page and 'Manual access' in page
    with store.transaction() as db:
        db.execute('UPDATE boutique_checkout SET live=0')
    assert '0 paid shops' in c.get('/admin').text
    with store.transaction() as db:
        db.execute('UPDATE boutique_checkout SET live=1,paid_until=?',(store.now()-1,))
    page=c.get('/admin?filter=review').text
    assert '0 paid shops' in page and 'Review in Stripe' in page

def test_expiry_window_and_first_payment_grace():
    s={'active':1}
    t=dict(phase='',paid_until=0,state='trial',expires=259201,expired=False,custom=False,requested=False)
    def flags(**kwargs):
        return panel.describe(s,dict(t,**kwargs),None,{'setup':{}},1)['flags']
    assert 'ending' in flags() and 'ending' not in flags(expires=259202)
    assert 'attention' in flags(requested=True,expires=400000)
    assert 'expired' in flags(expires=1,expired=True)
    assert 'expired' not in flags(expires=1,phase='scheduled')
    assert 'review' in flags(expires=1-7200,phase='scheduled')
    assert 'trial' not in flags(state='paused')
    assert 'paid' not in flags(state='active')

def test_restore_and_purge_only_named_shop(service):
    c,_=service
    shop=activate(c)
    sid=shop['id']
    with store.transaction() as db:
        db.execute("UPDATE boutique_trials SET expires=? WHERE shop_id=?",(store.now()-20,sid))
        store.put(db,'brand:'+sid,{'colour':'#123456'})
        db.execute('INSERT INTO pwa_gate VALUES(?)',(sid,))
    assert 'The bin is empty' in c.get('/admin?tab=bin').text
    assert action(c,shop,'delete').status_code==409
    assert action(c,shop,confirm='').status_code==400
    assert action(c,shop,slug='willow').status_code==409
    assert action(c,shop).status_code==303
    first=revision(shop)
    assert shop['slug'] not in c.get('/admin?tab=trials').text
    assert shop['slug'] in c.get('/admin?tab=bin').text
    assert c.get('/shop/'+shop['slug']).status_code==404
    assert c.get('/admin/shops/'+shop['slug']).status_code==404
    assert c.get('/book/'+shop['slug']).status_code==404
    assert action(c,shop,'delete',revision=first,name='wrong').status_code==400
    assert send(c,'/admin/trial',dict(shop_id=sid,action='activate',confirm='on'),'/admin').status_code==409
    with store.connect() as db:
        assert not db.execute("SELECT 1 FROM outbox WHERE shop_id=? AND status='queued'",(sid,)).fetchone()
        assert not db.execute('SELECT 1 FROM sessions JOIN users ON users.id=sessions.user_id WHERE users.shop_id=?',(sid,)).fetchone()
    assert action(c,shop,'restore',revision=first).status_code==303
    assert 'Trial expired' in c.get('/admin?tab=trials').text
    assert c.get('/shop/'+shop['slug']).status_code==200
    assert action(c,shop).status_code==303
    assert action(c,shop,'delete',revision=first).status_code==409
    assert action(c,shop,'delete',revision=revision(shop)).status_code==303
    with store.connect() as db:
        assert not db.execute('PRAGMA foreign_key_check').fetchall()
        assert not db.execute('SELECT 1 FROM shops WHERE id=?',(sid,)).fetchone()
        assert not store.settings(db,'brand:'+sid)
        assert not db.execute('SELECT 1 FROM pwa_gate WHERE scope=?',(sid,)).fetchone()
        assert db.execute("SELECT count(*) FROM shops").fetchone()[0]==2
        assert db.execute("SELECT count(*) FROM users").fetchone()[0]==3
        assert db.execute("SELECT count(*) FROM audit WHERE action LIKE 'Permanently deleted%'").fetchone()[0]==1
    assert c.get('/admin').status_code==200

@pytest.mark.parametrize('phase',['creating','open','scheduled','paid','attention','review','continued'])
def test_protect_billing(service,phase):
    c,_=service
    shop=activate(c)
    with store.transaction() as db:
        if phase=='continued':
            db.execute("UPDATE boutique_trials SET state='active'")
        else:
            link(db,shop,phase)
    assert action(c,shop).status_code==409
    with store.connect() as db:
        assert not db.execute('SELECT 1 FROM admin_bin').fetchone()

def test_preserve_customer_records_even_if_binned(service):
    c,_=service
    ident=make_booking()
    with store.connect() as db:
        shop=dict(db.execute("SELECT * FROM shops WHERE slug='willow'").fetchone())
    assert action(c,shop).status_code==303
    assert 'Bride accounts are protected' in c.get('/admin?tab=bin').text
    assert action(c,shop,'delete',revision=revision(shop)).status_code==409
    assert action(c,shop,'restore',revision=revision(shop)).status_code==303
    with store.connect() as db:
        assert db.execute('SELECT 1 FROM appointments WHERE id=?',(ident,)).fetchone()

def test_admin_only_and_recheck_before_delete(service):
    c,_=service
    with store.connect() as db:
        shop=dict(db.execute("SELECT * FROM shops WHERE slug='willow'").fetchone())
    assert c.post(PATH,data={}).status_code==403
    person=owner('willow')
    set_password(person['id'])
    with TestClient(main.app,base_url='https://testserver') as other:
        assert login(other,person['email']).status_code==303
        payload={'shop_id':shop['id'],'slug':'willow','action':'bin','confirm':'on'}
        redirect=other.post(PATH,data=payload,follow_redirects=False)
        assert redirect.status_code==303 and redirect.headers['location']=='/admin'
        other.cookies.set('bb_session',other.cookies.get('bb_shop_'+shop['id']),path='/')
        assert other.post(PATH,data=payload,follow_redirects=False).status_code==403
    assert action(c,shop).status_code==303
    with store.transaction() as db:
        db.execute("INSERT INTO stripe_connections(shop_id,mode,account) VALUES(?,'live','acct_protected')",(shop['id'],))
    assert action(c,shop,'delete',revision=revision(shop)).status_code==409

def test_unused_manual_shop_and_empty_trial_directory(service):
    c,_=service
    make_booking('rose')
    page=c.get('/admin?filter=quiet').text
    assert 'No brides or bookings (1)' in page
    with store.connect() as db:
        shop=dict(db.execute("SELECT * FROM shops WHERE slug='willow'").fetchone())
    assert action(c,shop).status_code==303
    assert c.get('/shop?shop='+shop['id']).status_code==404
    assert action(c,shop,'delete',revision=revision(shop)).status_code==303
    assert 'The bin is empty' in c.get('/admin?tab=bin').text
    assert 'No trials yet' in c.get('/admin?tab=trials').text
    with store.connect() as db:
        assert not db.execute('PRAGMA foreign_key_check').fetchall()
        assert db.execute('SELECT count(*) FROM appointments').fetchone()[0]==1
        assert not db.execute('SELECT 1 FROM users WHERE shop_id=?',(shop['id'],)).fetchone()

def test_stale_admin_actions_and_password_reset_after_removal(service):
    c,_=service
    person=owner('rose')
    with store.connect() as db:
        shop=dict(db.execute("SELECT * FROM shops WHERE slug='rose'").fetchone())
    assert action(c,shop).status_code==303
    sid=shop['id']
    assert send(c,'/admin/mail',dict(shop_id=sid,subject='Old form',body='Test'),'/admin?tab=email').status_code==400
    assert send(c,'/admin/user',dict(id=person['id'],action='invite'),'/admin?tab=accounts').status_code==409
    assert send(c,'/admin/invoice',dict(shop_id=sid,amount='20',due='2027-01-02',description='Test'),'/admin?tab=invoices').status_code==400
    with TestClient(main.app,base_url='https://testserver') as visitor:
        send(visitor,'/forgot',{'email':person['email']})
    with store.connect() as db:
        assert not db.execute("SELECT 1 FROM outbox WHERE shop_id=? AND status='queued'",(sid,)).fetchone()
        assert not db.execute('SELECT 1 FROM tokens WHERE user_id=?',(person['id'],)).fetchone()
        assert not db.execute('SELECT 1 FROM invoices WHERE shop_id=?',(sid,)).fetchone()

def test_restore_preserves_previous_suspension(service):
    c,_=service
    with store.transaction() as db:
        db.execute("UPDATE shops SET active=0 WHERE slug='rose'")
        shop=dict(db.execute("SELECT * FROM shops WHERE slug='rose'").fetchone())
    assert action(c,shop).status_code==303
    assert action(c,shop,'restore',revision=revision(shop)).status_code==303
    assert c.get('/shop/rose').status_code==404
    with store.connect() as db:
        assert not db.execute('SELECT 1 FROM admin_bin').fetchone()
        assert db.execute("SELECT active FROM shops WHERE slug='rose'").fetchone()[0]==0
