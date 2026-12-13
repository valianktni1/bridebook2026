"""Run in a fresh process from the repository root with PYTHONPATH=. and httpx installed."""
import os, tempfile
from datetime import timedelta
from fastapi.testclient import TestClient

tmp=tempfile.TemporaryDirectory()
os.environ.update(DATA_DIR=tmp.name,MAIL_WORKER='false',BACKUP_WORKER='false')
from app import main as m
with TestClient(m.app,follow_redirects=False) as client:
    with m.transaction() as c:
        for name in ['rose','lily']:
            c.execute("INSERT INTO shops(id,name,slug,email,hours,created) VALUES(?,?,?,?,?,?)",
                      (name,name,name,name+'@example.org',m.json.dumps(m.DEFAULT_HOURS),m.now()))
        for role in ['owner','admin','staff']:
            c.execute("INSERT INTO users(id,name,email,role,shop_id,created) VALUES(?,?,?,?,?,?)",
                      (role,role,role+'@example.org',role,None if role=='admin' else 'rose',m.now()))
            c.execute('INSERT INTO sessions VALUES(?,?,?,?)',(m.digest(role),role,'csrf',m.now()+3600))
    from unittest.mock import patch
    from app import checkout
    with m.transaction() as c:
        c.execute("INSERT INTO advanced_requests(id,shop_id,name,email,contact,plan,created,stage) VALUES('request','rose','Rose','rose@example.org','owner','Advanced',0,'Inventory enabled')")
        m.put(c,'advanced-guide:request',{'enabled_payments':True})
    desk='/shop/rose/payments'
    client.cookies.set('bb_shop_rose','owner')
    from app import stripe_setup
    with patch.object(stripe_setup, 'BASE', 'https://testserver'), patch.object(checkout, 'BASE', 'https://testserver'), patch.dict(os.environ, IVORY_STRIPE_KEY='sk_test_mock', IVORY_CONNECT_SECRET='whsec_mock', IVORY_CONNECT_ACCOUNTS='{}'):
        calls = []
        def stripe_api(path, values=None, idempotency=None):
            calls.append(path)
            if path == 'accounts':
                assert idempotency.endswith('-rose')
                return {'id': 'acct_TestRose'}
            if path == 'account_links':
                assert values['account'] == 'acct_TestRose'
                return {'url': 'https://connect.stripe.com/setup/test'}
            assert path == 'accounts/acct_TestRose'
            return {'id': 'acct_TestRose', 'charges_enabled': True, 'payouts_enabled': True}
        with patch.object(stripe_setup, 'stripe', stripe_api):
            assert client.post(desk+'/stripe', data={'csrf':'invalid'}).status_code == 403
            for _ in range(2):
                response = client.post(desk+'/stripe', data={'csrf':'csrf'})
                assert response.headers['location'] == 'https://connect.stripe.com/setup/test'
            assert calls.count('accounts') == 1 and checkout.account('rose') is None
            assert client.get(desk+'/stripe/return').status_code == 303
            assert checkout.account('rose') == 'acct_TestRose' and checkout.account('lily') is None
    print("Tenant Stripe onboarding checks passed")
