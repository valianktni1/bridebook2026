"""Ivory Bridal 2.0 release checks, using only temporary boutiques."""
import io
import re
from datetime import timedelta

from fastapi.testclient import TestClient
from PIL import Image
from test_service import service, free_day, make_booking, send, csrf, login, set_password
from test_trials import activate
from app import atelier, booking, main, store

ROOT = '/admin/shops/willow'

def visit_type(slug):
    with store.connect() as db:
        return db.execute("""SELECT t.id FROM types t JOIN shops s ON t.shop_id=s.id
            WHERE s.slug=? AND t.active=1 AND t.public=1 LIMIT 1""",(slug,)).fetchone()[0]

def test_public_week_and_waiting_request(service):
    c,_=service
    c.cookies.clear()
    page=c.get('/book/willow')
    token=re.search('name="csrf" type="hidden" value="([^"]+)"', page.text)[1]
    day=free_day()
    q=dict(type_id=visit_type('willow'),date=day,staff_id='any')
    url='/book/willow/availability'
    days=c.get(url,params=dict(q,week=1)).json()['days']
    assert len(days)==7
    for row in days:
        assert bool(row['free'])==bool(c.get(url,params=dict(q,date=row['day'])).json()['times'])
    upper=(booking.today()+timedelta(days=365)).isoformat()
    assert len(c.get(url,params=dict(q,week=1,date=upper)).json()['days'])==1
    data=dict(csrf=token, type_id=q['type_id'], from_date=day, to_date=day, name='New bride',
              phone='07700900133', email='bride@example.invalid', guests=0, privacy='on')
    wait='/book/willow/waiting'
    for invalid,status in [({'privacy':''},400),({'guests':500},400),({'type_id':visit_type('rose')},400),
                           ({'csrf':csrf(page)},403),({'company':'Bot'},400)]:
        assert c.post(wait,data={**data,**invalid}).status_code==status
    for name in ('First name','Changed name'):
        r=c.post(wait,data=dict(data,name=name),follow_redirects=False)
        assert r.status_code==303 and 'waiting=received' in r.headers['location']
    with store.connect() as db:
        rows=db.execute("""SELECT u.name,s.slug FROM waitlist w JOIN users u ON w.user_id=u.id
            JOIN shops s ON s.id=w.shop_id WHERE w.shop_id=u.shop_id""").fetchall()
        assert [tuple(r) for r in rows]==[('First name','willow')]
        assert not db.execute('SELECT 1 FROM appointments').fetchone()
        assert not db.execute("SELECT 1 FROM outbox WHERE recipient='bride@example.invalid'").fetchone()

def test_trial_progress_and_paused_public_requests(service):
    c,_=service
    shop=activate(c)
    page=c.get('/admin?tab=trials')
    assert 'Trial started' in page.text and 'Copy setup link' in page.text
    assert 'Last recorded team action' in page.text
    assert '/shop/'+shop['slug']+'/onboarding' in page.text
    with store.transaction() as db:
        db.execute("UPDATE boutique_trials SET state='paused' WHERE shop_id=?",(shop['id'],))
    path='/book/'+shop['slug']
    assert c.post(path+'/waiting',data={}).status_code==503
    assert c.get(path+'/availability').status_code==503

def test_fitting_records_and_private_calendar(service):
    c,_=service
    ident=make_booking()
    other=make_booking(suffix='second')
    with store.transaction() as db:
        db.execute("UPDATE appointments SET status='confirmed',staff_notes='Secret fabric notes'")
        bid=db.execute('SELECT bride_id FROM appointments WHERE id=?',(ident,)).fetchone()[0]
    data={'bride':bid,'Waist':'79.5'}
    assert send(c,'/admin/shops/rose/measurements',data,'/admin').status_code==404
    assert send(c,ROOT+'/measurements',dict(data,Waist=-1),'/admin').status_code==400
    assert send(c,ROOT+'/measurements',data,'/admin').status_code==303
    assert 'Waist 79.5 cm' in c.get(ROOT+'?tab=brides&bride='+bid).text
    assert 'Waist 79.5 cm' in c.get(ROOT+'/export/brides').text
    assert 'Waist 79.5 cm' not in c.get('/admin/shops/rose/export/brides').text
    set_password(bid)
    with TestClient(main.app,base_url='https://testserver') as bride:
        assert login(bride,'one@example.com').status_code==303
        portal=bride.get('/bride')
        assert 'Waist 79.5' not in portal.text and 'Secret fabric notes' not in portal.text
        calendar='/bride/visits/'+ident+'/calendar'
        assert calendar in portal.text
        ics=bride.get(calendar)
        assert 'BEGIN:VEVENT' in ics.text and 'Secret fabric notes' not in ics.text
        assert bride.get('/bride/visits/'+other+'/calendar').status_code==404
        with store.transaction() as db:
            db.execute("UPDATE appointments SET status='cancelled' WHERE id=?",(ident,))
        assert bride.get(calendar).status_code==404
    assert send(c,'/admin/user',{'action':'anonymise','id':bid},'/admin').status_code==303
    with store.connect() as db:
        assert not db.execute('SELECT * FROM fitting_records').fetchone()

def test_cover_is_tenant_scoped(service):
    c,_=service
    img=io.BytesIO()
    Image.new('RGB',(900,600),'navy').save(img,'PNG')
    url=ROOT+'/cover'
    data={'csrf':csrf(c.get('/admin'))}
    assert c.post(url,data=data,files={'cover':('bad.jpg',b'not an image')}).status_code==400
    assert c.post(url,data=data,files={'cover':('cover.png',img.getvalue())},follow_redirects=False).status_code==303
    assert '/brand/willow/cover' in c.get('/book/willow').text
    assert c.get('/brand/willow/cover').headers['content-type']=='image/jpeg'
    assert c.get('/brand/rose/cover').status_code==404
    assert c.post(url,data=dict(data,remove=1),follow_redirects=False).status_code==303
    assert c.get('/brand/willow/cover').status_code==404

def test_performance_uses_unique_visitors():
    def visit(b,status='attended'):
        return dict(bride_id=b,status=status,stylist='Alex',staff_id='one')
    visits=[visit(1),visit(1),visit(2),visit(3,'cancelled'),visit(4,'no-show')]
    orders=[dict(bride_id=1,total=180000,paid=30000),dict(bride_id=5,total=10000,paid=10000)]
    p=atelier.performance([],visits,orders,[])
    assert (p['conversion'],p['returning'],p['cancelled'],p['missed'])==('50%',1,1,1)
    assert p['due']==150000 and p['average']==95000
    assert p['team']==[('Alex',2,'50%')]
