"""Use only the isolated service and fictional mail queue."""
import re
import pytest
from fastapi.testclient import TestClient
from app import main, store, access_help
from test_service import service, send, csrf, owner, login, P, set_password

EMAIL='willow@example.com'
PATH='/shop/willow'


def request_reset(c, address=EMAIL):
    response=send(c,PATH+'/forgot',dict(email=address))
    assert response.status_code==200
    assert 'Check your email' in response.text and 'spam or junk' in response.text
    assert 'Send password link' not in response.text
    with store.connect() as db:
        row=db.execute("SELECT * FROM outbox WHERE recipient=? ORDER BY rowid DESC LIMIT 1",(address,)).fetchone()
    assert row['subject']=='Reset your Ivory Bridal password'
    assert 'Only the newest' in row['body'] and 'Willow Bridal' in row['body']
    return re.search(r'/activate\?token=(\S+)',row['body'])[1]


def save(c,token):
    return send(c,'/activate',dict(token=token,password=P,confirm=P),'/activate?token='+token)


def test_four_requests_invalidate_old_forms_and_confirm_once(service):
    admin,_=service
    with TestClient(main.app,base_url='https://testserver') as c:
        old=request_reset(c)
        before=c.get('/activate?token='+old)
        assert 'Save my password' in before.text
        other,third,latest=[request_reset(c) for _ in range(3)]
        for token in (old,other,third,'invented',''):
            r=c.get('/activate?token='+token)
            assert r.status_code==400 and 'newest email' in r.text
            assert 'name="password"' not in r.text and 'href="/forgot"' in r.text
        r=c.post('/activate',data=dict(csrf=csrf(before),token=old,password=P,confirm=P))
        assert r.status_code==400 and 'no longer valid' in r.text
        assert not owner('willow')['password']
        with store.connect() as db:
            assert db.execute("SELECT COUNT(*) FROM outbox WHERE recipient=? AND status='queued' AND category='account'",(EMAIL,)).fetchone()[0]==1
        assert latest not in admin.get('/admin?tab=email').text
        uri='/activate?token='+latest
        assert c.get(uri).headers['cache-control']=='no-store'
        assert c.get(uri).status_code==200
        bad=send(c,'/activate',dict(token=latest,password=P,confirm='different'),uri)
        assert bad.status_code==400 and 'must match' in bad.text and P not in bad.text
        result=save(c,latest)
        assert result.status_code==303 and result.headers['location']==PATH+'?created=1'
        assert c.get(uri).status_code==400
        assert 'Password saved' in c.get(result.headers['location']).text
        assert 'Password saved' not in c.get(result.headers['location']).text
        assert send(c,PATH,dict(email=EMAIL,password=P)).status_code==303
    with store.connect() as db:
        info=access_help.diagnostics(db)[owner('willow')['id']]
        assert info['changed'] and info['signed'] and info['mailed'] and not info['locked']
    view=admin.get('/admin?tab=accounts').text
    assert 'Sign-in help' in view and 'Last password change' in view and 'href="/shop/willow"' in view
    assert latest not in view and P not in view


@pytest.mark.parametrize('change',["UPDATE tokens SET expires=0","UPDATE shops SET active=0 WHERE slug='willow'",
                                  "UPDATE users SET active=0 WHERE email='willow@example.com'"])
def test_link_stops_working_even_if_already_open(service,change):
    with TestClient(main.app,base_url='https://testserver') as c:
        token=request_reset(c)
        uri='/activate?token='+token
        form=c.get(uri)
        with store.transaction() as db:
            db.execute(change)
        assert c.get(uri).status_code==400
        assert c.post('/activate',data=dict(csrf=csrf(form),token=token,password=P,confirm=P)).status_code==400
        assert not owner('willow')['password']


def test_verified_recovery_clears_only_matching_email_pause(service):
    admin,_=service
    with TestClient(main.app,base_url='https://testserver') as c:
        token=request_reset(c)
        with store.transaction() as db:
            for addr in (EMAIL,'rose@example.com'):
                db.execute("INSERT OR REPLACE INTO limits VALUES (?,?,?)",('login:'+addr,10,store.now()+90))
        blocked=send(c,PATH,dict(email=EMAIL,password=P,**{'continue':'trial'}))
        assert blocked.status_code==429 and 0<int(blocked.headers['retry-after'])<=91
        assert 'name="continue" value="trial"' in blocked.text and 'Forgot your password?' in blocked.text
        assert 'Sign-in paused for this email' in admin.get('/admin?tab=accounts').text
        with store.connect() as db:
            before=dict(db.execute("SELECT key,count FROM limits"))
        assert save(c,token).status_code==303
        with store.connect() as db:
            after=dict(db.execute("SELECT key,count FROM limits"))
        del before['login:'+EMAIL]
        assert before==after and any(k.startswith('forgot:') for k in after)
        assert any(k.startswith('login-ip:') for k in after)
        assert send(c,PATH,dict(email=EMAIL,password=P)).status_code==303


def test_unrelated_account_and_in_session_change(service):
    admin,_=service
    user=owner('willow')
    set_password(user['id'])
    with TestClient(main.app,base_url='https://testserver') as c:
        token=request_reset(c)
        r=send(c,PATH+'/forgot',dict(email='rose@example.com'))
        assert 'Check your email' in r.text
        assert c.get('/activate?token='+token).status_code==200
        assert login(c,EMAIL).status_code==303
        updated=P+' updated'
        r=send(c,PATH+'/account',dict(current_password=P,password=updated,confirm=updated))
        assert 'Password saved' in c.get(r.headers['location']).text
        assert c.get('/activate?token='+token).status_code==400
        assert login(c,EMAIL).status_code==401
        assert send(c,PATH,dict(email=EMAIL,password=updated)).status_code==303


def test_admin_reset_delivery_and_stale_queue(service,monkeypatch):
    from app import mail
    admin,_=service
    user=owner('willow')
    delivered=[]
    monkeypatch.setattr(mail,'deliver',lambda row,config:delivered.append(row['id']))
    with store.transaction() as db:
        store.put(db,'smtp',{'enabled':True})
        db.execute("UPDATE outbox SET status='sent'")
        store.queue(db,EMAIL,'Set your Bridebook password',store.BASE+'/activate?token=old',
                    user['shop_id'],user['id'])
    mail.tick()
    assert not delivered
    page='/admin?tab=accounts'
    result=send(admin,'/admin/user',dict(action='reset',id=user['id']),page)
    assert 'Password+email+queued' in result.headers['location']
    assert 'Unused until' in admin.get(page).text
    mail.tick()
    assert len(delivered)==1
    with store.connect() as db:
        assert access_help.diagnostics(db)[user['id']]['delivery']=='sent'
        assert db.execute('SELECT subject FROM outbox WHERE id=?',delivered).fetchone()[0]==access_help.SUBJECT
    assert 'Accepted by mail provider' in admin.get(page).text
    assert '/activate?token=' not in admin.get('/admin?tab=email').text
