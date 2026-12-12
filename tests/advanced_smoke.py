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
    url='/shop/rose/advanced'
    data=dict(name='Rose',email='rose@example.org',csrf='csrf',interest='yes',shop_id='lily')
    client.cookies.set('bb_shop_rose','owner')
    client.cookies.set('bb_shop_lily','owner')
    assert client.post('/shop/lily/advanced',data=data).status_code==303
    assert client.post('/admin/advanced',data=data).status_code!=200
    home=client.get('/shop/rose?tab=overview')
    assert 'id="advanced-info"' in home.text,home.text[:180]
    assert client.post(url,data=dict(data,csrf='bad')).status_code==403
    for field in ['interest','name','email']:
        assert client.post(url,data=dict(data,**{field:''})).status_code==400
    for _ in range(2):
        assert client.post(url,data=data).status_code==303
    with m.connect() as c:
        row,=c.execute('SELECT * FROM advanced_requests')
        assert row['shop_id']=='rose'
        msg,=c.execute('SELECT * FROM outbox')
        assert msg['recipient']=='sales@ivorydigital.uk' and msg['subject']=='Ivory Digital Bridal – Advanced Upgrade Enquiry'
    client.cookies.set('bb_shop_rose','staff')
    assert client.post(url,data=data).status_code==403
    client.cookies.set('bb_session','admin')
    assert '1 new' in client.get('/admin/advanced').text
    tomorrow=(m.datetime.now(m.TZ).date()+timedelta(days=1)).isoformat()
    quote=dict(csrf='csrf',stage='Price agreed',id=row['id'],revision=0,base='60',extra='20',renewal=tomorrow)
    assert client.post('/admin/advanced',data=dict(quote,extra='-1')).status_code==400
    assert client.post('/admin/advanced',data=quote).status_code==303
    assert client.post('/admin/advanced',data=quote).status_code==409
    client.cookies.set('bb_shop_rose','owner')
    assert '£80.00' in client.get('/shop/rose?tab=overview').text
    with m.connect() as c:
        assert not c.execute('SELECT 1 FROM invoices').fetchone()
    print('Advanced smoke checks passed')
