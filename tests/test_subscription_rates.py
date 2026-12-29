"""Price changes for new signups must never rewrite a subscription or its access."""
import pytest
from test_service import service, send
from test_trial_reminders import boutique, stripe, rows
from test_advanced_access import plans
from test_boutique_admin import account, form
from app import boutique_billing as billing, boutique_rates as rates, advanced_access, store

@pytest.mark.parametrize('plan,amount',[('standard',2000),('advanced',4000)])
@pytest.mark.parametrize('stage',['scheduled','paid'])
@pytest.mark.parametrize('legacy',[True,False])
def test_existing_subscription_survives_new_catalogue(boutique,plans,monkeypatch,plan,amount,stage,legacy):
    c,s,path=boutique
    advanced,created,session,sub=plans
    offer=form(c,s,'pricing',standard='32',advanced='53')
    deadline=rows('SELECT expires FROM boutique_trials')[0]['expires']
    assert send(c,path+'/trial',dict(action='stripe',deadline=deadline,plan=plan,quoted=amount)).status_code==303
    if legacy:
        with store.transaction() as db:
            db.execute("DELETE FROM settings WHERE key=?",('agreed-rate:'+s['id'],))
    session['status']='complete'
    item=sub['items']['data'][0]
    if plan=='advanced':
        item['price']=advanced
    invoice=dict(status='paid',amount_paid=amount,currency='gbp')
    if stage=='paid':
        sub['latest_invoice']=invoice
    billing.refresh(s['id'])
    assert rows('SELECT phase FROM boutique_checkout')==[dict(phase=stage)]
    assert send(c,account(s),offer).status_code==409
    assert 'Edit monthly prices' not in c.get(account(s)).text
    original=rows('SELECT price,subscription FROM boutique_checkout')
    # Simulate replacing new-signup defaults in a future release. No Stripe writes.
    monkeypatch.setattr(rates,'DEFAULT',dict(standard=3200,advanced=5300))
    monkeypatch.setenv('IVORY_BOUTIQUE_PRICE','price_new')
    session_count=len(created)
    sub['latest_invoice']=invoice
    item['current_period_end']+=31*86400
    billing.refresh(s['id'])
    assert rows('SELECT price,subscription FROM boutique_checkout')==original
    assert rows('SELECT state,monthly FROM boutique_trials')==[dict(state='active',monthly=amount)]
    assert rows('SELECT phase,paid_until FROM boutique_checkout')==[dict(phase='paid',paid_until=item['current_period_end'])]
    with store.connect() as db:
        assert bool(advanced_access.entitled(db,s['id']))==(plan=='advanced')
    assert f'£{amount//100} total / month' in c.get(account(s)).text
    assert f'£{amount//100} monthly payment is confirmed' in c.get(path+'/trial').text
    assert len(created)==session_count==1
    assert not rows("SELECT * FROM outbox WHERE subject LIKE '%subscription needs a check%'")


def test_manual_renewal_requires_prior_notice(service):
    from test_boutique_admin import change
    c,_=service
    shop=rows("SELECT * FROM shops WHERE slug='rose'")[0]
    assert change(c,shop,'manual',level='advanced',total='40',renewal='2099-01-01').status_code==303
    proposal=dict(level='advanced',total='53',renewal='2099-02-01')
    for bad in [{},dict(notice_date='2099-01-01',notice_given='on'),dict(notice_date='2020-01-01')]:
        assert change(c,shop,'manual',**proposal,**bad).status_code==400
    assert rows('SELECT base+extra total FROM advanced_requests')==[dict(total=4000)]
    mail=rows('SELECT * FROM outbox')
    assert change(c,shop,'manual',**proposal,notice_date='2026-01-01',notice_given='on').status_code==303
    assert rows('SELECT base+extra total FROM advanced_requests')==[dict(total=5300)]
    assert rows('SELECT * FROM outbox')==mail
    assert 'Notice confirmed for 2026-01-01' in c.get(account(shop)).text
