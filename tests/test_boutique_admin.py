"""Fictional tenants only. No live Stripe, no SMTP."""
import re
import pytest
from test_service import service,send,csrf
from test_trial_reminders import boutique,rows,stripe,letters,reminders
from test_advanced_access import plans
from test_trials import activate
from app import store,advanced_access,boutique_billing as billing


def account(s):
    return '/admin/boutiques/'+s['slug']


def form(c,s,op,**extra):
    page=c.get(account(s))
    assert page.status_code==200
    rev=re.search('name="revision" value="([^"]+)"',page.text)
    assert rev
    return dict(shop_id=s['id'],operation=op,revision=rev[1],confirm='on',**extra)


def change(c,s,op,**extra):
    return send(c,account(s),form(c,s,op,**extra))


def saved():
    return [rows('SELECT * FROM '+table+' ORDER BY rowid') for table in
            ('shops','users','boutique_trials','boutique_checkout','advanced_requests','outbox','settings','invoices','audit')]


def test_read_only_navigation_and_setup(boutique):
    c,s,path=boutique
    with store.transaction() as db:
        store.put(db,'onboarding:'+s['id'],dict(done=['details','visits']))
    assert change(c,s,'grant').status_code==303
    with store.transaction() as db:
        a=advanced_access.enquiry(db,s['id'])
        store.put(db,'advanced-guide:'+a['id'],dict(stock={'done':[1]},payments={'done':[]}))
    before=saved()
    for url in ['/admin','/admin?tab=shops','/admin?tab=trials','/admin/advanced','/admin/shops/'+s['slug']]:
        assert account(s) in c.get(url).text
    html=c.get(account(s)).text
    for fragment in ('2/3','1/5','0/5','Advanced tools','Turn off free Advanced','£40','£20','Setup progress'):
        assert fragment in html,fragment
    assert 'willow@example.com' not in html
    assert saved()==before
    c.cookies.delete('bb_session')
    assert c.get(account(s),follow_redirects=False).status_code in (303,403)
    assert account(s) not in c.get(path).text


def test_guards_no_data_loss_and_trial_isolation(boutique):
    c,s,path=boutique
    other=activate(c,'second@example.org')
    first=rows("SELECT * FROM boutique_trials ORDER BY rowid")
    before=saved()
    data=form(c,s,'grant')
    assert c.post(account(s),data=data).status_code==403
    assert send(c,account(other),data).status_code==409
    assert send(c,account(s),dict(data,confirm='')).status_code==400
    assert saved()==before
    assert send(c,account(s),data).status_code==303
    assert send(c,account(s),data).status_code==409
    assert change(c,s,'stop').status_code==303
    assert rows('SELECT * FROM boutique_trials ORDER BY rowid')==first
    assert not rows('SELECT * FROM boutique_checkout')
    assert change(c,s,'extend',extension_days='99').status_code==400
    assert change(c,s,'extend',extension_days='14').status_code==303
    after=rows('SELECT * FROM boutique_trials ORDER BY rowid')
    assert after[0]['expires']==first[0]['expires']+14*86400 and after[1]==first[1]
    assert change(c,s,'suspend').status_code==303
    assert c.get(path).status_code==404
    assert change(c,s,'suspend').status_code==303
    assert rows('SELECT * FROM boutique_trials ORDER BY rowid')==after
    assert rows('SELECT * FROM outbox ORDER BY rowid')==before[5]


def test_advanced_is_one_forty_pound_item_not_sixty(boutique,plans):
    c,s,path=boutique
    advanced,created,session,sub=plans
    assert change(c,s,'grant').status_code==303
    end=rows('SELECT expires FROM boutique_trials')[0]['expires']
    old_offer=form(c,s,'pricing',standard='10',advanced='15')
    old_extension=form(c,s,'extend',extension_days='7')
    args=dict(action='stripe',plan='advanced',deadline=end,quoted='4000')
    for _ in range(2):
        assert send(c,path+'/trial',args).headers['location']==session['url']
    data,=created
    assert {k:v for k,v in data.items() if k.startswith('line_items')}=={
        'line_items[0][quantity]':1,'line_items[0][price]':'price_plus'}
    assert advanced['unit_amount']==4000
    assert '£40 a month' in data['custom_text[submit][message]']
    assert send(c,path+'/trial',dict(args,plan='standard',quoted='2000')).status_code==409
    assert send(c,account(s),old_offer).status_code==409
    assert send(c,account(s),old_extension).status_code==409
    session['status']='complete'
    sub['items']['data'][0]['price']=advanced
    sub['latest_invoice']=dict(currency='gbp',amount_paid=6000,status='paid')
    billing.refresh(s['id'])
    assert rows('SELECT state FROM boutique_trials')==[dict(state='trial')]
    assert rows('SELECT phase FROM boutique_checkout')==[dict(phase='attention')]
    sub['latest_invoice']['amount_paid']=4000
    billing.refresh(s['id'])
    assert rows('SELECT state,monthly FROM boutique_trials')==[dict(state='active',monthly=4000)]
    assert '£40 total / month' in c.get(account(s)).text
    assert 'Edit monthly prices' not in c.get(account(s)).text


@pytest.mark.parametrize('plan,n',[('standard',4000),('advanced',2750),('advanced',2000)])
def test_custom_offer_isolated_and_verified(boutique,stripe,monkeypatch,plan,n):
    c,s,path=boutique
    standard,created,session,sub=stripe
    standard['product']='prod_demo'
    previous=billing.api
    prices={}
    def api(cfg,route,**kw):
        if route=='prices':
            if 'params' in kw:
                return {'data':[]}
            data=kw['data']
            assert data['recurring[interval]']=='month' and data['currency']=='gbp'
            assert data['product']=='prod_demo' and kw['idem']==data['lookup_key']
            new=dict(standard,id='price_offer',unit_amount=data['unit_amount'],lookup_key=data['lookup_key'])
            prices['price_offer']=new
            return new
        if route=='prices/price_offer':
            return prices['price_offer']
        return previous(cfg,route,**kw)
    monkeypatch.setattr(billing,'api',api)
    first=rows('SELECT * FROM boutique_trials')
    offer=dict(standard='20',advanced='40')
    offer[plan]=str(n/100)
    assert change(c,s,'pricing',**offer).status_code==303
    assert first==rows('SELECT * FROM boutique_trials')
    assert not created and not rows('SELECT * FROM boutique_checkout')
    label='£27.50' if n==2750 else '£'+str(n//100)
    assert label+' a month' in c.get(path+'/trial').text
    reminders()
    assert label+' a month' in letters()[0]['body']
    args=dict(action='stripe',plan=plan,deadline=first[0]['expires'])
    assert send(c,path+'/trial',args).status_code==409
    assert send(c,path+'/trial',dict(args,quoted=n)).status_code==303
    assert created[0]['line_items[0][price]']=='price_offer'
    assert label+' a month' in created[0]['custom_text[submit][message]']
    session['status']='complete'
    sub['items']['data'][0]['price']=prices['price_offer']
    sub['latest_invoice']=dict(currency='gbp',amount_paid=n,status='paid')
    billing.refresh(s['id'])
    assert rows('SELECT state,monthly FROM boutique_trials')==[dict(state='active',monthly=n)]
    with store.connect() as db:
        assert bool(advanced_access.entitled(db,s['id']))==(plan=='advanced')
    assert label+' total / month' in c.get(account(s)).text


def test_invalid_price_never_changes_existing_trial(boutique,monkeypatch):
    c,s,path=boutique
    monkeypatch.setattr(billing,'config',lambda:None)
    before=saved()
    for value in ['0','-1','20.001','NaN','30.50']:
        assert change(c,s,'pricing',standard='20',advanced=value).status_code==400
    assert saved()==before


def test_manual_offer_is_a_total_and_profile_preserves_access(service):
    c,_=service
    s=rows("SELECT * FROM shops WHERE slug='willow'")[0]
    assert change(c,s,'manual',level='advanced',total='40',renewal='2099-01-01').status_code==303
    assert rows('SELECT base,extra FROM advanced_requests')==[dict(base=2000,extra=2000)]
    assert '£40.00 total' in c.get(account(s)).text
    assert change(c,s,'profile',name='Willow Studio',email='new@example.org',active='',slug='new').status_code==303
    assert rows("SELECT active,name FROM shops WHERE slug='willow'")==[dict(active=1,name='Willow Studio')]
    assert change(c,s,'manual',level='standard').status_code==303
    assert not rows('SELECT * FROM boutique_checkout')


def test_no_early_manual_conversion(boutique):
    c,s,path=boutique
    assert change(c,s,'continue_manual').status_code==409
    with store.transaction() as db:
        db.execute('UPDATE boutique_trials SET expires=?',(store.now()-1,))
    assert change(c,s,'continue_manual').status_code==303
    assert rows('SELECT state,monthly FROM boutique_trials')==[dict(state='active',monthly=2000)]
    assert not rows('SELECT * FROM boutique_checkout')


def test_two_line_subscription_never_activates(boutique,plans):
    c,s,path=boutique
    advanced,created,session,sub=plans
    deadline=rows('SELECT expires FROM boutique_trials')[0]['expires']
    assert send(c,path+'/trial',dict(action='stripe',plan='advanced',deadline=deadline)).status_code==303
    session['status']='complete'
    sub['items']['data'].append(dict(sub['items']['data'][0],price=advanced))
    sub['latest_invoice']=dict(currency='gbp',amount_paid=6000,status='paid')
    billing.refresh(s['id'])
    assert rows('SELECT state FROM boutique_trials')==[dict(state='trial')]
    assert 'Stripe paid' not in c.get(account(s)).text
