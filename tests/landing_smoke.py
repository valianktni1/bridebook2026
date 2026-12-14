"""Run with PYTHONPATH=. python tests/landing_smoke.py"""
import os, tempfile, re
from fastapi.testclient import TestClient
tmp=tempfile.TemporaryDirectory()
os.environ.update(DATA_DIR=tmp.name,MAIL_WORKER='false',BACKUP_WORKER='false')
from app import main as m
with TestClient(m.app,follow_redirects=False) as client:
    assert client.get('/').headers['location']=='/setup'
    with m.transaction() as c:
        for name in ['rose','lily']:
            c.execute("INSERT INTO shops(id,name,slug,email,hours,created) VALUES(?,?,?,?,?,?)",
                      (name,name,name,name+'@example.org',m.json.dumps(m.DEFAULT_HOURS),m.now()))
        for role,shop in [('owner','rose'),('staff','lily'),('admin',None)]:
            c.execute("INSERT INTO users(id,name,email,role,shop_id,created) VALUES(?,?,?,?,?,?)",
                      (role,role,role+'@example.org',role,shop,m.now()))
            c.execute('INSERT INTO sessions VALUES(?,?,?,?)',(m.digest(role),role,'csrf',m.now()+3600))
    page=client.get('/')
    assert page.status_code==200 and 'Start free 30-day trial' in page.text
    for path in ['/login','/signup','/book/rose','/shop/rose','/admin',*re.findall(r'src="(/static/landing/[^"]+)"',page.text)]:
        assert client.get(path).status_code==200,path
    client.cookies.set('bb_shop_rose','owner',path='/shop')
    assert client.get('/shop?landing=1').json()=={'resume':True}
    assert client.get('/shop').headers['location'].startswith('/shop/rose')
    client.cookies.set('bb_shop_lily','staff',path='/shop')
    assert client.get('/shop?landing=1').json()=={'resume':False}
    client.cookies.set('bb_session','admin')
    assert client.get('/').headers['location']=='/admin'
    client.cookies.clear()
    client.cookies.set('bb_shop_lily','owner',path='/shop')
    assert client.get('/shop?landing=1').json()=={'resume':False}
print('Landing smoke passed')
