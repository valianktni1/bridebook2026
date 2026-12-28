"""Three-screen owner setup, offline websites and isolated shop records."""
import base64
import io
import json
import re
from PIL import Image
from test_service import service, send, csrf, owner
from test_trials import activate, smtp_ready
from app import store, boutique_site, collection_import, quick_setup


SITE = 'https://willow.example/'


def website(monkeypatch):
    log = []
    buf = io.BytesIO()
    Image.new('RGB', (720, 210), '#963853').save(buf, format='PNG')
    pages = {
        SITE: (b'''<meta name="theme-color" content="#712D52">
            <script type="application/ld+json">{"@graph":[{"@type":"ClothingStore","name":"Willow Bridal",
            "logo":{"url":"/logo.png"},"openingHoursSpecification":[
            {"dayOfWeek":["Monday","https://schema.org/Tuesday"],"opens":"10:00","closes":"17:00"}]}]}</script>
            <a href="/find-us">Contact the shop</a><a href="https://outside.example/">Contact</a>
            <img src="https://outside.example/logo.jpg">''', 'text/html'),
        SITE+'find-us': (b'''<p>0161 555 0300</p><a href="mailto:info@willow.example">Contact</a>
            <p>16 Main Street, Manchester M1 2PE</p>
            <p>Wednesday to Friday: 10.30am - 5pm</p><p>Sat 10am-1pm, 2pm-5pm</p><p>Sunday closed</p>''','text/html'),
        SITE+'logo.png': (buf.getvalue(),'image/png')
    }
    def fetch(url,deadline,limit=0,site=None):
        log.append(url)
        return url,*pages.get(url,(b'','missing'))
    monkeypatch.setattr(collection_import,'fetch',fetch)
    return log


def revision(client,root):
    return re.search(r'name="revision" value="([^"]+)"',client.get(root).text)[1]


def save(client,root,stage,**data):
    return send(client,root+'/save',dict(stage=stage,revision=revision(client,root))|data,root)


def week(sid):
    data = dict(rooms='2',buffer='15',open1='on',from1='10:30',to1='17:15')
    with store.connect() as db:
        for row in db.execute('SELECT * FROM types WHERE shop_id=? AND active=1',(sid,)):
            key = row['id']
            data.update({'length_'+key:'75','guests_'+key:'2','show_'+key:'on'})
    return data


def test_public_website_suggestions_are_reviewed_before_saving(service,monkeypatch):
    c,folder = service
    shop = activate(c)
    root = '/shop/'+shop['slug']+'/onboarding'
    sid = shop['id']
    requests = website(monkeypatch)
    response = send(c,root+'/website',dict(website='willow.example'),root)
    assert response.status_code==200
    result = response.json()
    assert requests==[SITE+'robots.txt',SITE,SITE+'find-us',SITE+'logo.png']
    assert result['name']=='Willow Bridal'
    assert result['address']=='16 Main Street, Manchester M1 2PE'
    assert result['phone']=='0161 555 0300' and result['email']=='info@willow.example'
    assert result['colour']=='#712d52' and result['check']==['Saturday']
    assert Image.open(io.BytesIO(base64.b64decode(result['logo']))).size==(600,175)
    assert result['hours']['0']==result['hours']['1']==dict(open=True,**{'from':'10:00','to':'17:00'})
    assert result['hours']['2']['from']==result['hours']['4']['from']=='10:30'
    assert result['hours']['6']=={'open':False} and '5' not in result['hours']
    with store.connect() as db:
        assert dict(db.execute('SELECT * FROM shops WHERE id=?',(sid,)).fetchone())==shop
        assert store.settings(db,'brand:'+sid,{})=={}
    r = save(c,root,'boutique',name='Willow',email=result['email'],address=result['address'],
             phone='0161 555 0123',website=SITE,source=SITE,colour=result['colour'],
             site_logo=result['logo'],use_logo='on',site_hours=json.dumps(result['hours']),check_days='Saturday')
    assert r.status_code==303 and r.headers['location']==root+'?stage=hours'
    with store.connect() as db:
        saved = db.execute('SELECT * FROM shops WHERE id=?',(sid,)).fetchone()
        assert saved['hours']==shop['hours'] and saved['phone']=='0161 555 0123'
        assert saved['email']==result['email'] and owner(shop['slug'])['email']=='trial@example.com'
        assert (folder/'uploads'/store.settings(db,'brand:'+sid,{})['logo']).exists()
        assert store.settings(db,'collection-site:'+sid,'')==SITE
        assert db.execute('SELECT count(*) FROM dresses WHERE shop_id=?',(sid,)).fetchone()[0]==0
    view = c.get(root).text
    assert 'Please check Saturday' in view and 'name="from1" type="time" value="10:00"' in view
    assert save(c,root,'hours',**week(sid)).status_code==303
    with store.connect() as db:
        hours = json.loads(db.execute('SELECT hours FROM shops WHERE id=?',(sid,)).fetchone()[0])
        assert not hours[0]['open'] and hours[1]['from']=='10:30'
        assert 'suggested' not in store.settings(db,'onboarding:'+sid,{})


def test_no_website_resume_preview_and_finish_without_extras(service):
    c,_ = service
    smtp_ready()
    shop = activate(c)
    sid = shop['id']
    studio = '/shop/'+shop['slug']
    root = studio+'/onboarding'
    assert 'data-profile' in c.get(root).text and '0/3' in c.get(root).text
    assert save(c,root,'share').status_code==400
    assert save(c,root,'boutique',name='Rose Bridal',email=shop['email']).status_code==303
    assert send(c,root+'/save',{'action':'later'},root).status_code==303
    assert 'Continue setup' in c.get(studio+'?tab=overview').text
    assert 'data-hours' in c.get(root).text
    r = save(c,root,'hours',**week(sid))
    assert r.status_code==303 and r.headers['location']==root+'?stage=share'
    view = c.get(root).text
    assert '75 minutes' in view and '/book/'+shop['slug'] in view and 'Send test email' in view
    assert 'Rose Bridal' in view and 'id="qs-embed"' in view
    assert save(c,root,'share').status_code==303
    with store.connect() as db:
        state=quick_setup.progress(db,shop)
        assert state['complete'] and state['count']==state['total']==3 and not state['deferred']
        assert not store.settings(db,'booking-form-reviewed:'+sid,{})
        assert not db.execute('SELECT 1 FROM appointments').fetchone()
        assert not db.execute('SELECT 1 FROM boutique_checkout').fetchone()
        assert not db.execute("SELECT 1 FROM outbox WHERE category='launch-check'").fetchone()
    assert 'More settings to explore later' in c.get(studio+'?tab=overview').text
    r = send(c,studio+'/readiness/email',dict(return_to='share'),root)
    assert r.status_code==303 and r.headers['location'].startswith(root+'?stage=share&')
    assert 'Resend test email' in c.get(root).text


def test_stale_or_invalid_saves_leave_shop_and_appointments_alone(service):
    c,folder = service
    s = activate(c)
    root = '/shop/'+s['slug']+'/onboarding'
    old = revision(c,root)
    profile = dict(name='Rose Bridal',email=s['email'])
    assert save(c,root,'boutique',**profile,use_logo='on',site_logo='invalid').status_code==400
    assert save(c,root,'boutique',**profile,website='http://127.0.0.1/').status_code==400
    assert save(c,root,'boutique',**profile).status_code==303
    assert save(c,root,'boutique',**profile,revision=old).status_code==409
    data = week(s['id'])
    assert save(c,root,'hours',**(data|dict(to1='10:00'))).status_code==400
    assert save(c,root,'hours',**(data|dict(to1='11:00'))).status_code==400
    assert save(c,root,'hours',**{k:v for k,v in data.items() if not k.startswith('show_')}).status_code==400
    with store.connect() as db:
        assert db.execute('SELECT hours FROM shops WHERE id=?',(s['id'],)).fetchone()[0]==s['hours']
        assert not db.execute('SELECT 1 FROM types WHERE duration=75').fetchone()
        assert quick_setup.progress(db,s)['count']==1


def test_admin_and_legacy_setup_compatibility(service):
    c,_=service
    sid = owner('willow')['shop_id']
    root = '/admin/shops/willow/onboarding'
    with store.transaction() as db:
        store.put(db,'onboarding:'+sid,dict(done=['brand','details','visits','team'],deferred=True))
    assert 'qs-share' in c.get(root).text
    assert 'data-brand-form' in c.get(root+'?step=brand').text
    assert save(c,root,'share',reviewed='on').status_code==303
    with store.connect() as db:
        assert store.settings(db,'booking-form-reviewed:'+sid,{})['fingerprint']
        assert 'team' in store.settings(db,'onboarding:'+sid,{})['done']
    assert 'data-profile' in c.get('/admin/shops/rose/onboarding').text
    assert 'data-profile' in c.get(root+'?stage=boutique').text


def test_only_current_owners_can_scan_or_change_their_boutique(service,monkeypatch):
    c,_ = service
    s = activate(c)
    root = '/shop/'+s['slug']+'/onboarding'
    calls = website(monkeypatch)
    token = csrf(c.get(root))
    for endpoint in ('/website','/save'):
        assert c.post(root+endpoint,data={'website':SITE}).status_code==403
        foreign = c.post('/shop/willow/onboarding'+endpoint,data={'website':SITE,'csrf':token},follow_redirects=False)
        assert foreign.status_code in (303,401,403)
    with store.transaction() as db:
        db.execute('UPDATE boutique_trials SET expires=? WHERE shop_id=?',(store.now()-10,s['id']))
    assert send(c,root+'/website',dict(website=SITE),root).status_code==403
    assert send(c,root+'/save',dict(action='later'),root).status_code==403
    with store.transaction() as db:
        db.execute("UPDATE users SET role='staff' WHERE shop_id=?",(s['id'],))
    assert c.get(root).status_code==403
    assert c.post(root+'/website',data={'csrf':token,'website':SITE}).status_code==403
    assert calls==[]


def test_conflicting_times_and_structured_data():
    hours,values={},{}
    boutique_site.read_page('''<style>:root {--e-global-color-primary:#954473}</style>
      <address>The Old Mill<br>Manchester<br>M1 1AA</address>
      <meta itemprop="openingHours" content="Tu-Th 09:30-17:00">
      <a href="tel:+441615550100">Telephone</a>
      <p>Tuesday 10am – 6pm</p><p>Sat &amp; Sun 11:00 to 16:00</p>''',SITE,values,hours,[],[])
    assert values=={'address':'The Old Mill, Manchester, M1 1AA','colour':'#954473','phone':'+441615550100'}
    assert hours[1] is None and hours[2]['from']==hours[3]['from']=='09:30'
    assert hours[5]['to']==hours[6]['to']=='16:00'
    boutique_site.text_hours(hours,'Monday 2 to 5pm')
    assert hours[0] is None


def test_blocked_website_continues_manually(monkeypatch):
    def restricted(url,deadline,limit,site):
        assert url==SITE+'robots.txt'
        return url,b'User-agent: *\nDisallow: /','text/plain'
    monkeypatch.setattr(collection_import,'fetch',restricted)
    assert boutique_site.discover(SITE)=={'hours':{},'check':[]}
