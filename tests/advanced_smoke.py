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
    path='/shop/rose/inventory'
    admin='/admin/inventory-access'
    assert client.get(path).status_code==403
    def post(url,**data):
        return client.post(url,data={'csrf':'csrf',**data}).status_code
    access=dict(id=row['id'],operation='enable',revision=1)
    assert post(admin,**access)==400
    assert post(admin,**access,confirm='yes')==303
    assert post(admin,**access,confirm='yes')==409
    assert 'Enable inventory' not in client.get('/admin/advanced').text
    assert '✦ Inventory' in client.get('/shop/rose?tab=overview').text
    assert 'New stock item' in client.get(path+'?new=1').text
    with m.transaction() as c:
        for sid in ['lily','rose']:
            c.execute('INSERT INTO dresses(id,shop_id,name) VALUES(?,?,?)',(sid,sid,'Lace'))
    create=dict(action='Create',name='Gown',code='AB12',qty=2,threshold=1,cost='50',retail='135.50',kind='Sample')
    assert post(path,**create,dress='lily')==400
    assert post(path,**create,dress='rose')==303
    assert post(path,**dict(create,code='ab12'))==400
    with m.connect() as c:
        item,=c.execute('SELECT * FROM inventory_items')
    def move(action,revision,qty=0):
        return post(path,id=item['id'],revision=revision,action=action,qty=qty)
    assert '£100.00' in client.get(path).text
    assert move('Sale',1,3)==400
    assert move('Sale',1,1)==303
    assert move('Sale',1,1)==409
    assert 'AB12' in client.get(path+'?view=low&q=ab12').text
    assert move('Delivery',2,2)==303
    assert move('Return',3,1)==303
    assert move('Write-off',4,1)==303
    assert move('Archive',5)==400
    assert move('Stocktake',5,0)==303
    assert move('Archive',6)==303
    assert move('Delivery',7,1)==400
    assert move('Restore',7)==303
    assert 'Stock history' in client.get(path+'?item='+item['id']).text
    client.cookies.set('bb_shop_rose','staff')
    assert client.get(path).status_code==403
    assert move('Delivery',8,1)==403
    assert post(admin,operation='prepare',shop='lily')==303
    with m.transaction() as c:
        c.execute("UPDATE advanced_requests SET stage='Inventory enabled',base=2000,extra=0,renewal=? WHERE shop_id='lily'",(tomorrow,))
        c.execute("INSERT INTO users(id,role,shop_id,email,name,created) VALUES('other','owner','lily','other@example.org','Lily',1)")
        c.execute("INSERT INTO sessions VALUES(?,?,?,?)",(m.digest('other'),'other','csrf',m.now()+3600))
    client.cookies.set('bb_shop_lily','other')
    assert client.get('/shop/lily/inventory?item='+item['id']).status_code==404
    assert post('/shop/lily/inventory',id=item['id'],action='Sale',qty=1,revision=8)==404
    assert post('/shop/lily/inventory',**create)==303
    client.cookies.set('bb_shop_rose','owner')
    orders='/shop/rose/orders'
    with m.transaction() as c:
        for person in ['one','two','three','four','foreign']:
            sid='lily' if person=='foreign' else 'rose'
            c.execute("INSERT INTO users(id,role,shop_id,email,name,created) VALUES(?,'bride',?,?,?,1)",(person,sid,person+'@example.org',person))
        c.execute("INSERT INTO types(id,shop_id,name,duration) VALUES('type','rose','Visit',60)")
        c.execute("""INSERT INTO appointments(id,shop_id,bride_id,staff_id,type_id,date,time,duration,room,created)
                    VALUES('visit','rose','one','staff','type',?,'11:00',60,1,1)""",(tomorrow,))
    assert move('Delivery',8,2)==303
    assert client.get(orders+'?customer=foreign').status_code==404
    assert client.get(orders+'?customer=two&visit=visit').status_code==404
    assert client.get(orders+'?customer=one&visit=visit').status_code==200
    assert client.get(orders+'?directory=1').status_code==200
    assert post(orders+'/supplier',revision=0,name='North Couture')==303
    with m.connect() as c:
        supplier=c.execute('SELECT id FROM trade_suppliers').fetchone()[0]
    def qty():
        with m.connect() as c:
            return c.execute('SELECT qty FROM inventory_items WHERE id=?',(item['id'],)).fetchone()[0]
    sale=dict(customer='one',revision=0,visit='visit',source='stock',stage='Arrived',item=item['id'],
              style='Rose',cost='55',total='249',paid='100',deposit='100')
    assert post(orders,**sale)==303 and qty()==1
    assert post(orders,**sale)==409 and qty()==1
    sale.update(revision=1,stage='Fittings')
    assert post(orders,**sale)==303 and qty()==1
    sale.update(revision=2,stage='Cancelled')
    assert post(orders,**sale)==303 and qty()==2
    sale.update(revision=3)
    assert post(orders,**sale)==303 and qty()==2
    special=dict(customer='two',revision=0,source='supplier',stage='Ordered',supplier=supplier,
                 style='Evening suit',total='399',cost='170',paid='80',deposit='80',expected='2020-01-01',
                 event_day=tomorrow,fitting=tomorrow,measurements='private fitting detail',po='PO-1')
    assert post(orders,**dict(special,paid='20'))==400
    assert post('/shop/lily/orders',**dict(special,customer='foreign'))==404
    assert post(orders,**special)==303 and qty()==2
    assert post(orders,**dict(special,customer='three'))==400
    assert post(orders,**dict(special,customer='three',supplier='new',new_supplier='New designer',po='PO-2'))==303
    assert 'New designer' in client.get(orders+'?directory=1').text
    listing=client.get(orders).text
    overview=client.get('/shop/rose?tab=overview').text
    for label in ['Balance outstanding','Event at risk','Upcoming fitting','Delivery overdue']:
        assert label in listing and label in overview,label
    printout=client.get(orders+'?customer=two&print=1').text
    assert 'Evening suit' in printout and 'private fitting detail' not in printout and '399.00' not in printout
    assert '£319.00' in client.get(orders+'?customer=two').text
    assert 'PO-1' in client.get(orders+'?supplier='+supplier).text
    assert 'North Couture' not in client.get('/shop/lily/orders').text
    assert client.get('/shop/lily/orders?customer=two&print=1').status_code==404
    assert post('/shop/rose/gown-order',bride_id='one',revision=4,stage='Arrived',total='249',paid='100')==400
    client.cookies.set('bb_shop_rose','staff')
    assert client.get(orders).status_code==403
    assert post(orders,**special)==403
    client.cookies.set('bb_shop_rose','owner')
    print('Orders and supplier checks passed')
    assert post(admin,id=row['id'],revision=2,operation='disable',confirm='yes')==303
    assert client.get(path).status_code==403
    assert move('Delivery',8,1)==403
    assert client.get(orders).status_code==403
    with m.connect() as c:
        assert c.execute('SELECT count(*) FROM inventory_moves WHERE item_id=?',(item['id'],)).fetchone()[0]==11
        assert not c.execute('SELECT 1 FROM invoices').fetchone()
    print('Inventory checks passed')
