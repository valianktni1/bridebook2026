"""Disposable owner and platform sessions, with scripted Stripe responses."""
import pytest
from fastapi.testclient import TestClient
from test_service import service,send
from test_trial_reminders import boutique,stripe,rows,letters,reminders
from app import advanced_access as access, boutique_billing as billing, store, main, payments

ADMIN='/admin/advanced'
GRANT=ADMIN+'/trial'


def request_access(boutique):
    c,s,path=boutique
    assert send(c,path+'/advanced',dict(name=s['name'],email=s['email'],interest='yes'),path+'?tab=overview').status_code==303
    row,=rows('SELECT * FROM advanced_requests')
    return dict(id=row['id'],revision=row['revision'],operation='grant',
                deadline=rows('SELECT expires FROM boutique_trials')[0]['expires'])


def test_grant_stop_and_guardrails(boutique):
    c,s,path=boutique
    data=request_access(boutique)
    before=rows('SELECT * FROM boutique_trials'),rows('SELECT * FROM outbox')
    assert 'Enable free Advanced trial' in c.get(ADMIN).text
    assert c.post(GRANT,data=data).status_code==403
    assert send(c,GRANT,dict(data,deadline=1),ADMIN).status_code==400
    assert send(c,GRANT,data,ADMIN).status_code==303
    assert send(c,GRANT,data,ADMIN).status_code==409
    assert 'Free Advanced until' in c.get(ADMIN).text
    assert before==(rows('SELECT * FROM boutique_trials'),rows('SELECT * FROM outbox'))
    assert not rows('SELECT * FROM boutique_checkout')
    with store.connect() as db:
        assert access.entitled(db,s['id'])['stage']==access.TRIAL
        assert not payments.policy(db,s['id'])
        other=db.execute("SELECT id FROM shops WHERE slug='willow'").fetchone()[0]
        assert not access.entitled(db,other)
    assert 'Get started with Advanced' in c.get(path+'?tab=overview').text
    for url in ['/guide/stock','/guide/payments','/payments','/orders','/inventory','/orders?directory=1','/inventory?new=1']:
        result=c.get(path+url)
        assert result.status_code==200 and 'Agreed monthly total' not in result.text, url
    revoke=dict(data,revision=1,operation='stop',confirm='yes')
    assert send(c,GRANT,revoke,ADMIN).status_code==303
    assert c.get(path+'/inventory').status_code==403
    assert 'Get started with Advanced' not in c.get(path+'?tab=overview').text


def test_deployment_match_and_expiry(boutique,monkeypatch):
    c,s,path=boutique
    data=request_access(boutique)
    with pytest.raises(ValueError):
        access.grant_requested(s['slug'],'other@example.com')
    for _ in range(2):
        assert access.grant_requested(s['slug'],s['email'])==data['deadline']
    assert rows('SELECT revision FROM advanced_requests')==[dict(revision=1)]
    with store.transaction() as db:
        key='advanced-guide:'+data['id']
        guide=store.settings(db,key)
        guide['published']={'fee':'all','flat':2000}
        store.put(db,key,guide)
        assert payments.policy(db,s['id'])
        db.execute("UPDATE boutique_trials SET state='paused'")
        assert not payments.access(db,s['id'])[0]
        db.execute("UPDATE boutique_trials SET state='trial',expires=expires+86400")
        monkeypatch.setattr(store,'now',lambda:data['deadline'])
        assert access.entitled(db,s['id'])
        monkeypatch.setattr(store,'now',lambda:data['deadline']+86400)
        assert not access.entitled(db,s['id']) and not payments.policy(db,s['id'])
    assert c.get(path+'/inventory').status_code==403
    with pytest.raises(ValueError):
        access.grant_requested(s['slug'],s['email'])


@pytest.fixture
def plans(stripe,monkeypatch):
    standard,created,session,sub=stripe
    standard['product']='prod_demo'
    advanced=dict(standard,id='price_plus',unit_amount=4000,lookup_key=billing.ADVANCED_LOOKUP)
    api=billing.api
    def prices(cfg,path,**kwargs):
        if path=='prices':
            assert kwargs['params']['lookup_keys[]']==billing.ADVANCED_LOOKUP
            return dict(data=[advanced])
        if path=='prices/price_plus':
            return advanced
        return api(cfg,path,**kwargs)
    monkeypatch.setattr(billing,'api',prices)
    return advanced,created,session,sub


@pytest.mark.parametrize('grant,plan',[(True,'advanced'),(False,'advanced'),(True,'standard')])
def test_choose_plan_once(boutique,plans,grant,plan):
    c,s,path=boutique
    url=path+'/trial'
    if grant:
        assert send(c,GRANT,request_access(boutique),ADMIN).status_code==303
    reminders()
    assert '£40 a month in total' in letters()[0]['body']
    advanced,created,session,sub=plans
    deadline=rows('SELECT expires FROM boutique_trials')[0]['expires']
    values=dict(action='stripe',plan=plan,deadline=deadline)
    assert send(c,url,dict(values,plan='invalid')).status_code==400
    assert send(c,url,values).headers['location']==session['url']
    other='standard' if plan=='advanced' else 'advanced'
    assert send(c,url,dict(values,plan=other)).status_code==409
    assert send(c,url,values).headers['location']==session['url']
    data,=created
    amount=4000 if plan=='advanced' else 2000
    assert data['automatic_tax[enabled]']=='false'
    assert data['line_items[0][price]']==('price_plus' if amount==4000 else 'price_demo')
    assert data['subscription_data[billing_cycle_anchor]']==deadline
    assert f'£{amount//100} a month' in data['custom_text[submit][message]']
    assert len([k for k in data if k.endswith('[price]')])==1
    session['status']='complete'
    if amount==4000:
        sub['items']['data'][0]['price']=advanced
    assert f'Your first £{amount//100} payment' in c.get(url+'?checkout=return').text
    sub['latest_invoice']=dict(currency='gbp',amount_paid=6000-amount,status='paid')
    billing.refresh(s['id'])
    assert rows('SELECT state FROM boutique_trials')[0]['state']=='trial'
    sub['latest_invoice']['amount_paid']=amount
    billing.refresh(s['id'])
    assert rows('SELECT state,monthly FROM boutique_trials')==[dict(state='active',monthly=amount)]
    assert send(c,url,values).status_code==409
    with store.transaction() as db:
        assert bool(access.entitled(db,s['id']))==(amount==4000)
        assert not payments.policy(db,s['id'])
        db.execute("UPDATE boutique_checkout SET live=1")
    assert f'<strong>£{amount//100}</strong>' in c.get('/admin').text
    with store.transaction() as db:
        db.execute('UPDATE boutique_checkout SET paid_until=?',(store.now(),))
        assert not access.entitled(db,s['id'])


@pytest.mark.parametrize('bad',[dict(product='prod_other'),dict(active=False),dict(livemode=True),
                                dict(currency='eur'),dict(unit_amount=2000),dict(lookup_key='wrong')])
def test_invalid_catalogue_cannot_create_checkout(boutique,plans,bad):
    c,s,path=boutique
    advanced,created,*_=plans
    advanced.update(bad)
    deadline=rows('SELECT expires FROM boutique_trials')[0]['expires']
    assert send(c,path+'/trial',dict(action='stripe',deadline=deadline,plan='advanced')).status_code==409
    assert not created and not rows('SELECT * FROM boutique_checkout')


def test_switch_checkout_without_overlap(boutique,plans,monkeypatch):
    c,s,path=boutique
    url=path+'/trial'
    advanced,created,session,sub=plans
    end=rows('SELECT expires FROM boutique_trials')[0]['expires']
    start=dict(action='stripe',deadline=end,plan='advanced')
    assert send(c,url,start).status_code==303
    ref=session['client_reference_id']
    assert 'Close checkout and choose again' in c.get(url).text
    api=billing.api
    def expire(cfg,path,**kwargs):
        if path.endswith('/expire'):
            assert path=='checkout/sessions/cs_test_demo/expire'
            assert kwargs['data']=={} and kwargs['idem']=='switch-'+ref
            return session
        return api(cfg,path,**kwargs)
    monkeypatch.setattr(billing,'api',expire)
    assert send(c,url,dict(action='switch',ref='wrong')).status_code==409
    assert send(c,url,dict(action='switch',ref=ref)).status_code==409
    assert rows('SELECT * FROM advanced_checkouts')
    session.update(status='expired',subscription=None)
    assert send(c,url,dict(action='switch',ref=ref)).status_code==303
    assert not rows('SELECT * FROM advanced_checkouts')
    session.update(status='open')
    assert send(c,url,dict(start,plan='standard')).status_code==303
    assert send(c,url,dict(action='switch',ref=ref)).status_code==409
    assert rows('SELECT price FROM boutique_checkout')==[dict(price='price_demo')]


def test_only_admin_can_grant(boutique):
    c,s,path=boutique
    data=request_access(boutique)
    with TestClient(main.app,base_url='https://testserver') as owner:
        for cookie in c.cookies.jar:
            if cookie.name.startswith('bb_shop_'):
                owner.cookies.set(cookie.name,cookie.value)
        result=send(owner,GRANT,data,path+'?tab=overview')
        assert result.status_code==303 and result.headers['location']=='/admin'
        owner.cookies.set('bb_session',owner.cookies.get(main.shop_cookie(s)))
        assert send(owner,GRANT,data,path+'?tab=overview').status_code==403
    assert rows('SELECT stage FROM advanced_requests')==[dict(stage='New')]


def test_checkout_blocks_manual_or_free_grant(boutique,plans):
    c,s,path=boutique
    data=request_access(boutique)
    assert send(c,path+'/trial',dict(action='stripe',deadline=data['deadline'],plan='standard')).status_code==303
    assert send(c,GRANT,data,ADMIN).status_code==400
    with pytest.raises(ValueError):
        access.grant_requested(s['slug'],s['email'])
    assert 'Enable free Advanced trial' not in c.get(ADMIN).text
    assert send(c,ADMIN,dict(data,stage='Price agreed',base='20',extra='20',renewal='2099-09-01')).status_code==400


def test_cli_and_read_only_diagnostic(boutique,monkeypatch):
    import runpy
    import sys
    import subprocess
    import os
    c,s,path=boutique
    request_access(boutique)
    args=[s['slug'],s['email']]
    env=dict(os.environ,DATA_DIR=str(store.DATA))
    result=subprocess.run([sys.executable,'-m','app.advanced_access',*args],env=env,
                          capture_output=True,text=True,check=True)
    assert 'Advanced access verified' in result.stdout
    assert 'No subscription or charge created' in result.stdout
    cfg=dict(price='price_fixture',live=True,tax='off')
    seen=[]
    monkeypatch.setattr(billing,'config',lambda:cfg)
    monkeypatch.setattr(billing,'advanced_config',lambda x:seen.append(x))
    monkeypatch.setattr(sys,'argv',['app.advanced_access',*args,'--check-prices'])
    import warnings
    with warnings.catch_warnings():
        warnings.filterwarnings('ignore',message=".*app.advanced_access.*",category=RuntimeWarning)
        runpy.run_module('app.advanced_access',run_name='__main__')
    assert seen==[cfg]
    assert not rows('SELECT * FROM boutique_checkout')
