import base64
import json
import os
from datetime import datetime
import pytest
import requests
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from test_service import service, csrf, send, owner, set_password, make_booking, P
from test_trials import activate
from app import alerts, push, store, booking, main

ROOT='/shop/marks-boutique'
CENTRE=ROOT+'/notifications'

def subscription(suffix='phone'):
    key=ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(Encoding.X962,PublicFormat.UncompressedPoint)
    enc=lambda v:base64.urlsafe_b64encode(v).decode().rstrip('=')
    return json.dumps({'endpoint':'https://fcm.googleapis.com/fcm/send/'+suffix,
        'keys':{'auth':enc(os.urandom(16)),'p256dh':enc(key)}})

@pytest.fixture
def pilot(service):
    c,_=service
    with store.transaction() as db:
        db.execute("UPDATE shops SET slug='marks-boutique',name='Marks Boutique' WHERE slug='willow'")
        alerts.configure(db,'pilot')
    u=owner('marks-boutique')
    set_password(u['id'])
    assert send(c,ROOT,dict(email=u['email'],password=P)).status_code==303
    r=c.get(CENTRE)
    assert r.status_code==200
    return c,u

def test_pilot_manifest_access_and_trial(pilot):
    c,u=pilot
    m=c.get(ROOT+'/app.webmanifest').json()
    assert m['display']=='standalone' and m['start_url']==m['scope']==ROOT
    for icon in m['icons']:
        assert c.get(icon['src']).content.startswith(b'\x89PNG')
    assert c.get(ROOT+'/worker.js').headers['service-worker-allowed']==ROOT
    assert c.get('/shop/rose/app.webmanifest').status_code==404
    assert c.post(CENTRE,data={'action':'test'}).status_code==403
    assert 'ivory-app.js' not in c.get('/book/marks-boutique').text
    trial=activate(c)
    url='/shop/'+trial['slug']
    assert c.get(url+'/notifications').status_code==403
    with store.transaction() as db:
        alerts.configure(db,'all')
    assert 'ivory-app.js' in c.get(url+'/onboarding').text
    assert send(c,url+'/notifications',dict(action='enable',subscription=subscription())).status_code==200
    assert send(c,url+'/notifications',dict(action='test')).status_code==200
    with store.transaction() as db:
        db.execute('UPDATE boutique_trials SET expires=0')
    assert c.get(url+'/notifications').status_code==403
    assert push.deliver()
    with store.connect() as db:
        assert db.execute('SELECT count(*) FROM pwa_delivery').fetchone()[0]==0

def test_actual_push_encoding_and_revocation(pilot,monkeypatch):
    c,u=pilot
    captured=[]
    def transport(self,req,**kwargs):
        assert kwargs.get('allow_redirects') is False
        captured.append(req)
        response=requests.Response()
        response.status_code=201 if len(captured)==1 else 410
        response._content=b''
        return response
    monkeypatch.setattr(requests.Session,'send',transport)
    sub=subscription()
    assert send(c,CENTRE,dict(action='enable',subscription=sub)).json()['ok']
    assert send(c,CENTRE,dict(action='test')).json()['ok']
    assert push.deliver()
    req=captured[0]
    assert req.headers['Content-Encoding']=='aes128gcm'
    assert req.headers['Authorization'].startswith('vapid ')
    assert b'Ivory' not in req.body
    with store.connect() as db:
        assert b'googleapis' not in db.execute('select encrypted from pwa_devices').fetchone()[0].encode()
    assert send(c,CENTRE,dict(action='test')).json()['ok']
    assert push.deliver()
    with store.connect() as db:
        assert not db.execute('SELECT 1 FROM pwa_devices').fetchone()
    assert send(c,CENTRE,dict(action='enable',subscription=sub)).status_code==200
    assert send(c,ROOT+'/logout',{},CENTRE).status_code==303
    with store.connect() as db:
        assert not db.execute('SELECT 1 FROM pwa_devices').fetchone()

def test_booking_deep_link_and_filter(pilot):
    c,u=pilot
    visit=make_booking('marks-boutique')
    make_booking('rose','other')
    with store.transaction() as db:
        alerts.drain(db,store.now())
        rows=db.execute('SELECT * FROM pwa_inbox').fetchall()
        assert len(rows)==1 and rows[0]['topic']=='lead'
        assert rows[0]['ref']==visit and not rows[0]['detail']
    url=CENTRE+'/'+rows[0]['id']
    assert 'visit='+visit in c.get(url,follow_redirects=False).headers['location']
    assert c.get(url).status_code==200
    with store.transaction() as db:
        assert alerts.unread(db,u['id'])==0
        db.execute("UPDATE appointments SET time='14:30' WHERE id=?",(visit,))
        db.execute("UPDATE appointments SET status='cancelled' WHERE id=?",(visit,))
        alerts.drain(db,store.now())
        assert alerts.unread(db,u['id'])==2
    assert send(c,CENTRE,dict(action='read')).status_code==303
    assert send(c,CENTRE,dict(action='save',start='20:00',end='09:00',mine='on',visit='on')).status_code==303
    with store.transaction() as db:
        assert alerts.options(db,u)['topics']==['visit']
        assert alerts.unread(db,u['id'])==0

def test_orders_payments_collection_and_digests(pilot):
    c,u=pilot
    with store.transaction() as db:
        p=alerts.options(db,u)
        p['topics']=list(alerts.TOPICS)
        alerts.save(db,u,p)
    visit=make_booking('marks-boutique')
    with store.transaction() as db:
        a=db.execute('SELECT * FROM appointments WHERE id=?',(visit,)).fetchone()
        db.execute("""INSERT INTO bridal_orders(bride_id,shop_id,stage,total,paid,balance_due,updated)
            VALUES(?,?,'Ordered',10000,2000,'2026-01-01',?)""",(a['bride_id'],u['shop_id'],store.now()))
        db.execute("UPDATE bridal_orders SET stage='Ready to collect'")
        db.execute("INSERT INTO waitlist(id,shop_id,user_id,created) VALUES('w',?,?,?)",(u['shop_id'],a['bride_id'],store.now()))
        alerts.drain(db,store.now())
        for hour in (8,9,17):
            stamp=int(datetime.now(booking.TZ).replace(hour=hour).timestamp())
            alerts.schedule(db,stamp)
            alerts.schedule(db,stamp)
        topics=[r[0] for r in db.execute('SELECT topic FROM pwa_inbox')]
        for key in ('lead','bride','order','payment','ready','wait','summary','tomorrow','due'):
            assert topics.count(key)==1,topics
    assert c.get(CENTRE).status_code==200

def test_quiet_hours_staff_permissions_and_endpoints(pilot):
    c,u=pilot
    for endpoint in ['http://127.0.0.1/test','https://example.com/test','https://web.push.apple.com@example.invalid/test']:
        data=json.loads(subscription())
        data['endpoint']=endpoint
        assert send(c,CENTRE,dict(action='enable',subscription=json.dumps(data))).status_code==400
    assert send(c,CENTRE,dict(action='enable',subscription=subscription())).status_code==200
    with store.transaction() as db:
        p=alerts.options(db,u)
        p.update(quiet=True,start='20:00',end='08:00')
        for hour in (1,7,21):
            assert alerts.quiet(p,datetime.now(booking.TZ).replace(hour=hour))
        assert not alerts.quiet(p,datetime.now(booking.TZ).replace(hour=8))
        alerts.notify(db,u,p,'visit','visit','a','',int(datetime.now(booking.TZ).replace(hour=22).timestamp()))
        assert alerts.unread(db,u['id'])==1
        assert not db.execute('SELECT * FROM pwa_delivery').fetchone()
        db.execute("UPDATE users SET role='staff' WHERE id=?",(u['id'],))
    assert 'Payments &amp; deposits' not in c.get(CENTRE).text
    assert send(c,CENTRE,dict(action='save',payment='on',due='on',start='22:00',end='07:00')).status_code==303
    with store.connect() as db:
        assert alerts.options(db,u)['topics']==[]

def test_disposable_rehearsal(pilot,tmp_path):
    import subprocess, sys, zipfile, sqlite3
    c,u=pilot
    snap=tmp_path/'pilot.sqlite3'
    with store.connect() as live,sqlite3.connect(snap) as dest:
        live.backup(dest)
    archive=tmp_path/'fixture.zip'
    with zipfile.ZipFile(archive,'w') as z:
        z.write(snap,'bridebook.sqlite3')
        z.write(store.DATA/'secret.key','secret.key')
    subprocess.run([sys.executable,'-m','app.pilot_check',str(archive)],check=True)
    with store.connect() as db:
        assert db.execute("SELECT 1 FROM users WHERE name='Private preflight'").fetchone() is None

def test_first_screen_before_menu_and_manual_install(pilot):
    c,u=pilot
    for path in (ROOT, ROOT+'/onboarding', ROOT+'?tab=overview&studio_preview=0'):
        body=c.get(path).text
        assert body.count('data-install')==1
        assert body.index('data-install') < body.index('class="sidebar"')
        assert 'id="ib-close"' in body and 'Maybe later' in body
    for path in (ROOT+'?tab=settings',CENTRE):
        body=c.get(path).text
        assert body.count('id="ib-install"')==1
        assert 'id="ib-close"' not in body
    assert 'data-install' not in c.get(ROOT+'?tab=diary').text
    assert 'data-install' not in c.get('/book/marks-boutique').text
    with store.transaction() as db:
        alerts.configure(db,'all')
    trial=activate(c)
    url='/shop/'+trial['slug']+'/onboarding'
    page=c.get(url).text
    assert page.index('data-install')<page.index('class="sidebar"')


def test_install_without_push_on_signup_and_active_team(service):
    c,_=service
    shop=activate(c)
    root='/shop/'+shop['slug']
    page=c.get(root+'/onboarding').text
    assert 'id="signup-welcome"' in page and 'data-install' in page
    assert 'ivory-install.js' in page and 'data-alerts="0"' in page
    assert 'id="ib-opt-in"' not in page and 'href="'+root+'/notifications"' not in page
    assert c.get(root+'/notifications').status_code==403
    assert 'id="ib-install"' in c.get(root+'?tab=settings').text
    assert 'data-install' not in c.get('/admin/shops/'+shop['slug']).text
    assert 'ivory-install.js' not in c.get('/book/'+shop['slug']).text
    assert 'ivory-install.js' not in c.get('/signup').text
    assert 'ivory-install.js' not in c.get('/admin').text
    assert 'ivory-install.js' not in c.get('/shop/rose').text
    m=c.get(root+'/app.webmanifest').json()
    assert m['id']==m['scope']==m['start_url']==root and m['display']=='standalone'
    assert shop['name'] in m['name'] and shop['email'] not in json.dumps(m)
    assert c.get(root+'/worker.js').headers['service-worker-allowed']==root
    with store.transaction() as db:
        for table in ('pwa_gate','pwa_devices','pwa_preferences','trial_installs'):
            assert not db.execute('SELECT 1 FROM '+table).fetchone()
        db.execute('UPDATE boutique_trials SET expires=0')
    for suffix in ('/app.webmanifest','/worker.js'):
        assert c.get(root+suffix).status_code==404
    assert 'data-install' not in c.get(root+'/onboarding').text


def test_install_control_is_scoped_and_independent_of_existing_alerts(pilot):
    c,user=pilot
    assert send(c,CENTRE,dict(action='enable',subscription=subscription(),installed='1')).status_code==200
    trial=activate(c)
    target='/admin/installation'
    page='/admin?tab=shops'
    data=dict(shop_id=user['shop_id'],tab='shops',offer='hide')
    assert c.post(target,data=data).status_code==403
    assert send(c,target,{**data,'offer':'invalid'},page).status_code==400
    assert send(c,target,{**data,'shop_id':'unknown'},page).status_code==404
    result=send(c,target,data,page)
    assert result.status_code==303 and '#boutique-marks-boutique' in result.headers['location']
    body=c.get(result.headers['location']).text
    assert body.count('Show install button')==1 and 'Hide install button' in body
    for url in (ROOT,ROOT+'/onboarding',ROOT+'?tab=settings',CENTRE):
        body=c.get(url).text
        assert 'ivory-install.js' not in body and 'data-install' not in body
        assert 'ivory-app.js' in body
    assert c.get(ROOT+'/app.webmanifest').status_code==404
    assert c.get(ROOT+'/worker.js').status_code==200
    assert 'data-install' in c.get('/shop/'+trial['slug']+'/onboarding').text
    assert send(c,target,{**data,'offer':'show'},page).status_code==303
    assert 'data-install' in c.get(ROOT).text and c.get(ROOT+'/app.webmanifest').status_code==200
    with store.connect() as db:
        assert db.execute('SELECT COUNT(*) FROM trial_installs').fetchone()[0]==1
        assert db.execute('SELECT COUNT(*) FROM pwa_devices').fetchone()[0]==1
    # No platform cookie. A shop's session cannot change its own rollout.
    c.cookies.delete('bb_session')
    denied=send(c,target,data,ROOT)
    assert denied.status_code==303 and denied.headers['location']=='/admin'
    assert 'data-install' in c.get(ROOT).text
