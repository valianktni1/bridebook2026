"""Isolated shop owners, scripted Stripe and push transports. No network or card data."""
import pytest
from fastapi.testclient import TestClient
from test_service import service,send,P,owner
from test_trials import activate
from test_pwa import subscription
from app import main, store, trials, push, alerts, boutique_billing as billing

@pytest.fixture
def boutique(service):
    c,_=service
    s=activate(c)
    with store.transaction() as db:
        db.execute('UPDATE boutique_trials SET expires=?',(store.now()+3*86400,))
    return c,s,'/shop/'+s['slug']

def reminders():
    with store.transaction() as db:
        trials.tick(db)
        trials.tick(db)

def rows(sql):
    with store.connect() as db:
        return [dict(row) for row in db.execute(sql)]

def letters():
    return rows("SELECT * FROM outbox WHERE category='trial-ending'")

def test_owner_link_and_deadline(boutique,monkeypatch):
    c,s,path=boutique
    end=rows('SELECT expires FROM boutique_trials')[0]['expires']
    monkeypatch.setattr(trials,'now',lambda:end-259201)
    reminders()
    assert not letters()
    monkeypatch.setattr(trials,'now',lambda:end-259200)
    reminders()
    mail,=letters()
    assert mail['recipient']=='trial@example.com'
    assert '3 days' in mail['subject'] and path+'/trial' in mail['body']
    assert '£20 a month' in mail['body']
    assert 'id="iv-renew"' in c.get(path+'/onboarding').text
    assert 'id="iv-renew"' not in c.get('/book/'+s['slug']).text
    assert 'Email queued' in c.get('/admin?tab=trials').text
    assert mail['subject'] not in c.get(path+'?tab=messages').text
    with TestClient(main.app,base_url='https://testserver') as signed_out:
        signin=signed_out.get(path+'/trial')
        assert 'name="continue" value="trial"' in signin.text
        r=send(signed_out,path,dict(email='trial@example.com',password=P,**{'continue':'trial'}),path+'?continue=trial')
        assert r.headers['location']==path+'/trial'
    with store.transaction() as db:
        db.execute('UPDATE boutique_trials SET expires=expires+86400*7')
    reminders()
    assert letters()[0]['status']=='cancelled'
    assert 'id="iv-renew"' not in c.get(path+'/onboarding').text
    monkeypatch.setattr(trials,'now',lambda:end+4*86400)
    reminders()
    assert [m['status'] for m in letters()]==['cancelled','queued']

def enable(boutique,installed=True):
    c,s,path=boutique
    with store.transaction() as db:
        db.execute('INSERT INTO pwa_gate VALUES(?)',(s['id'],))
    assert send(c,path+'/notifications',dict(action='enable',subscription=subscription(),installed='1' if installed else '0')).status_code==200

@pytest.mark.parametrize('mode',['web','installed','expired','rejected','quiet','disabled','unreachable','ended','signedout'])
def test_push_and_fallback(boutique,monkeypatch,mode):
    c,s,path=boutique
    seen=[]
    def transport(key,sub,payload):
        seen.append(payload)
        return 410 if mode=='rejected' else 201
    monkeypatch.setattr(push,'send',transport)
    enable(boutique,mode!='web')
    if mode in ('disabled','quiet'):
        u=owner(s['slug'])
        with store.transaction() as db:
            p=alerts.options(db,u)
            if mode=='quiet':
                monkeypatch.setattr(alerts,'quiet',lambda *a:True)
            else:
                p['topics'].remove('trial')
                p['trial_choice']=True
                alerts.save(db,u,p)
    if mode=='expired':
        with store.transaction() as db:
            db.execute('UPDATE sessions SET expires=0 WHERE token IN (SELECT session FROM pwa_devices)')
    reminders()
    if mode=='unreachable':
        with store.transaction() as db:
            db.execute('UPDATE trial_reminders SET created=created-601')
        reminders()
    if mode=='ended':
        with store.transaction() as db:
            db.execute("UPDATE boutique_trials SET state='active'")
    if mode=='signedout':
        assert send(c,path+'/logout',{},path+'/onboarding').status_code==303
    assert bool(push.deliver())==(mode in ('rejected','installed','ended'))
    reminders()
    if mode=='installed':
        assert not letters()
        assert len(seen)==1 and sorted(seen[0])==['count','id','test','trialEnd']
        assert 'Push accepted' in c.get('/admin?tab=trials').text
        assert c.get(path+'/notifications/'+seen[0]['id'],follow_redirects=False).headers['location']==path+'/trial'
    elif mode=='ended':
        assert not letters() and not seen
    else:
        assert len(letters())==1 and len(seen)==int(mode=='rejected')

@pytest.fixture
def stripe(monkeypatch):
    monkeypatch.setattr(store,'BASE','https://testserver')
    monkeypatch.setenv('IVORY_BOUTIQUE_PRICE','price_demo')
    monkeypatch.setenv('IVORY_BOUTIQUE_KEY','rk_test_demo')
    monkeypatch.setenv('IVORY_BOUTIQUE_TAX','off')
    price=dict(active=True,livemode=False,id='price_demo',unit_amount=2000,currency='gbp',billing_scheme='per_unit',
               recurring=dict(interval='month',interval_count=1,usage_type='licensed'))
    session=dict(id='cs_test_demo',livemode=False,mode='subscription',status='open',url='https://checkout.stripe.com/test',subscription='sub_demo')
    sub=dict(id='sub_demo',livemode=False,status='active',collection_method='charge_automatically',
             items=dict(has_more=False,data=[dict(quantity=1,price=price,current_period_end=store.now()+30*86400)]))
    created=[]
    def api(cfg,path,*,data=None,params=None,idem=None):
        if path=='prices/price_demo':
            return price
        if path=='checkout/sessions':
            assert idem and data['client_reference_id']==idem
            session['client_reference_id']=idem
            sub.update(metadata={'ivory_ref':idem},billing_cycle_anchor=data.get('subscription_data[billing_cycle_anchor]'))
            created.append(data)
            return session
        if path=='checkout/sessions/cs_test_demo':
            return session
        assert path=='subscriptions/sub_demo'
        return sub
    monkeypatch.setattr(billing,'api',api)
    return price,created,session,sub

@pytest.mark.parametrize('remaining',[-60,2*86400])
def test_endive_checkout_encoded_card_filter(monkeypatch,remaining):
    from urllib.parse import parse_qs
    def capture_request(session,request,**kwargs):
        assert request.method=='POST' and request.url=='https://api.stripe.com/v1/checkout/sessions'
        assert request.headers['Stripe-Version']=='2026-12-16.endive'
        fields=parse_qs(request.body)
        assert {k:v for k,v in fields.items() if 'payment_method_types' in k}=={'allowed_payment_method_types[0]':['card']}
        assert fields['payment_method_collection']==['always'] and fields['automatic_tax[enabled]']==['false']
        assert fields['managed_payments[enabled]']==['false']
        assert '£20 a month' in fields['custom_text[submit][message]'][0]
        assert ('subscription_data[billing_cycle_anchor]' in fields)==(remaining>0)
        response=billing.requests.Response()
        response.status_code=200
        response._content=b'{"mode":"subscription"}'
        return response
    monkeypatch.setattr(billing.requests.Session,'send',capture_request)
    cfg=dict(key='rk_test_demo',tax='off')
    stamp=store.now()
    row=dict(ref='a'*32,created=stamp,deadline=stamp+remaining,price='price_demo')
    data=billing.checkout_data(cfg,row,'boutique')
    assert billing.api(cfg,'checkout/sessions',data=data,idem=row['ref'])=={'mode':'subscription'}

def test_no_early_charge_or_duplicate_and_verified_activation(boutique,stripe):
    c,s,path=boutique
    price,created,session,sub=stripe
    deadline=rows('SELECT expires FROM boutique_trials')[0]['expires']
    url=path+'/trial'
    assert 'Set up monthly payments' in c.get(url).text
    assert "form-action 'self' https://checkout.stripe.com" in c.get(url).headers['content-security-policy']
    assert 'checkout.stripe.com' not in c.get(path+'/onboarding').headers['content-security-policy']
    assert c.post(url,data={'action':'stripe','deadline':deadline}).status_code==403
    for _ in range(2):
        assert send(c,url,dict(action='stripe',deadline=deadline)).headers['location']==session['url']
    data,=created
    assert data['subscription_data[billing_cycle_anchor]']==deadline
    assert data['subscription_data[proration_behavior]']=='none'
    assert data['line_items[0][price]']=='price_demo'
    assert data['payment_method_collection']=='always'
    assert data['automatic_tax[enabled]']=='false'
    assert data['managed_payments[enabled]']=='false'
    assert {k:v for k,v in data.items() if 'payment_method_types' in k}=={'allowed_payment_method_types[0]':'card'}
    c.get(url+'?checkout=return')
    assert rows('SELECT state FROM boutique_trials')[0]['state']=='trial'
    session['status']='complete'
    sub['metadata']['ivory_ref']='wrong'
    billing.refresh(s['id'])
    assert rows('SELECT phase FROM boutique_checkout')[0]['phase']=='open'
    sub['metadata']['ivory_ref']=session['client_reference_id']
    assert 'Your card is set up' in c.get(url+'?checkout=return').text
    assert 'id="iv-renew"' not in c.get(path+'/onboarding').text
    reminders()
    assert not letters()
    assert rows('SELECT state FROM boutique_trials')[0]['state']=='trial'
    assert send(c,url,dict(action='stripe',deadline=deadline)).status_code==409
    sub['latest_invoice']={'currency':'gbp','amount_paid':500,'status':'paid'}
    billing.refresh(s['id'])
    assert rows('SELECT state FROM boutique_trials')[0]['state']=='trial'
    sub['latest_invoice']['amount_paid']=2000
    billing.refresh(s['id'])
    assert rows('SELECT state FROM boutique_trials')[0]['state']=='active'
    assert 'monthly payment is confirmed' in c.get(url).text
    # A mismatched amount and a later overdue renewal are distinct incidents.
    assert len(rows("SELECT * FROM outbox WHERE subject LIKE '%subscription needs a check'"))==1
    sub['status']='past_due'
    billing.refresh(s['id'])
    billing.refresh(s['id'])
    assert len(rows("SELECT * FROM outbox WHERE subject LIKE '%subscription needs a check'"))==2
    assert rows('SELECT state FROM boutique_trials')[0]['state']=='active'

def test_unsafe_price_and_expired_trial(boutique,stripe):
    c,s,path=boutique
    price,created,session,sub=stripe
    deadline=store.now()-3
    with store.transaction() as db:
        db.execute("UPDATE boutique_trials SET expires=?",(deadline,))
    url=path+'/trial'
    price['unit_amount']=3000
    assert send(c,url,dict(action='stripe',deadline=deadline)).status_code==409
    assert not created
    price['unit_amount']=2000
    assert send(c,url,dict(action='stripe',deadline=deadline)).status_code==303
    assert 'subscription_data[billing_cycle_anchor]' not in created[0]
    session['status']='expired'
    billing.refresh(s['id'])
    assert not rows('SELECT * FROM boutique_checkout')
    reminders()
    assert not letters()

def test_disabled_live_config_and_trial_window(boutique,stripe,monkeypatch):
    c,s,path=boutique
    monkeypatch.setattr(store,'BASE','https://bridebook.ivorydigital.uk')
    assert not billing.config()
    monkeypatch.setenv('IVORY_BOUTIQUE_KEY','rk_live_dummy')
    monkeypatch.delenv('IVORY_BOUTIQUE_LIVE',raising=False)
    assert not billing.config()
    monkeypatch.setenv('IVORY_BOUTIQUE_LIVE','enabled')
    assert billing.config()['live']
    with store.transaction() as db:
        db.execute('UPDATE boutique_trials SET expires=expires+2*86400')
    assert 'Set up monthly payments' not in c.get(path+'/trial').text

def test_offer_alerts_boutique_scope_and_opt_in(boutique):
    c,s,path=boutique
    assert c.get(path+'/notifications').status_code==403
    assert send(c,'/admin/trial/notifications',dict(shop_id=s['id']),'/admin?tab=trials').status_code==303
    assert c.get(path+'/notifications').status_code==200
    assert c.get('/shop/rose/app.webmanifest').status_code==404
    assert 'ib-opt-in' in c.get(path+'/onboarding').text
    assert not rows('SELECT * FROM pwa_devices')
    assert send(c,path+'/notifications',dict(action='enable',subscription=subscription())).status_code==200
    assert not rows('SELECT * FROM trial_installs')
    assert send(c,path+'/notifications',dict(action='installed')).status_code==200
    assert len(rows('SELECT * FROM trial_installs'))==1
    assert send(c,path+'/notifications',dict(action='disable')).status_code==200
    assert not rows('SELECT * FROM trial_installs')

def test_advanced_quote_and_role_privacy(boutique):
    c,s,path=boutique
    with store.transaction() as db:
        db.execute("""INSERT INTO advanced_requests(id,shop_id,name,email,contact,plan,created,stage,renewal)
                      VALUES('advanced',?,'Rose','qa@example.org','owner','Advanced',0,'Inventory enabled','2030-01-01')""",(s['id'],))
    reminders()
    assert not letters()
    assert 'id="iv-renew"' not in c.get(path+'/onboarding').text
    assert 'trial' not in alerts.topics(dict(role='staff'))
    assert 'trial' in alerts.topics(dict(role='owner'))

def test_background_reconciliation_with_browser_closed(boutique,stripe,monkeypatch):
    c,s,path=boutique
    price,created,session,sub=stripe
    end=rows('SELECT expires FROM boutique_trials')[0]['expires']
    assert send(c,path+'/trial',dict(action='stripe',deadline=end)).status_code==303
    session['status']='complete'
    with store.transaction() as db:
        db.execute('UPDATE boutique_checkout SET next_check=0')
    billing.refresh()
    reminders()
    assert not letters()
    assert rows('SELECT phase FROM boutique_checkout')[0]['phase']=='scheduled'
    sub['latest_invoice']={'currency':'gbp','amount_paid':2000,'status':'paid'}
    monkeypatch.setattr(store,'now',lambda:end+1)
    billing.refresh()
    assert rows('SELECT state FROM boutique_trials')[0]['state']=='active'

def test_no_duplicate_after_reading_plan(boutique):
    c,s,path=boutique
    enable(boutique)
    reminders()
    assert c.get(path+'/trial').status_code==200
    assert push.deliver()
    reminders()
    assert not letters()
    assert rows('SELECT channel FROM trial_reminders')[0]['channel']=='read'
