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
    # Multi-line sale and supplier order, including cross-shop and stale form attempts.
    assert post(path,**dict(create,kind='Accessory',name='Veil',code='VL-2',qty=5,retail='25',cost='10'))==303
    with m.connect() as c:
        veil=c.execute("SELECT id FROM inventory_items WHERE code='VL-2'").fetchone()[0]
        other=c.execute("SELECT id FROM inventory_items WHERE shop_id='lily'").fetchone()[0]
    def left():
        with m.connect() as c:
            return c.execute('SELECT qty FROM inventory_items WHERE id=?',(veil,)).fetchone()[0]
    label=path+'/labels?item='+veil
    for fmt in ['barcode','qr']:
        pdf=client.get(label+'&copies=13&fmt='+fmt)
        assert pdf.status_code==200 and pdf.content.startswith(b'%PDF')
    assert client.get(label+'&copies=101').status_code==400
    assert client.get(path+'/labels?item='+other).status_code==404
    multi=dict(sale,customer='four',visit='',stage='Arrived',revision=0,line_version='1',
               extra_item=[veil],extra_units=['2'])
    assert post(orders,**dict(multi,extra_item=[other]))==404
    assert post(orders,**dict(multi,extra_item=[veil,veil],extra_units=['1','1']))==400
    assert post(orders,**dict(multi,extra_units=['6']))==400
    assert post(orders,**dict(multi,paid='300'))==400
    assert qty()==2 and left()==5
    assert post(orders,**multi)==303 and qty()==1 and left()==3
    assert post(orders,**multi)==409
    assert '£199.00' in client.get(orders+'?customer=four').text
    assert post(orders,**dict(multi,revision=1,line_version=''))==409
    with m.transaction() as c:
        c.execute('UPDATE inventory_items SET retail=3000 WHERE id=?',(veil,))
    multi.update(revision=1,extra_units=['3'])
    assert post(orders,**multi)==303 and qty()==1 and left()==2
    assert '£224.00' in client.get(orders+'?customer=four').text
    multi.update(revision=2,stage='Cancelled')
    assert post(orders,**multi)==303 and qty()==2 and left()==5
    assert post(orders,**dict(multi,revision=3))==303 and qty()==2 and left()==5
    combo=dict(special,revision=1,line_version='1',extra_item=[veil],extra_units=['1'])
    assert post(orders,**combo)==303 and left()==4
    assert post('/shop/rose/gown-order',bride_id='two',revision=2,stage='Cancelled',total='429',paid='80')==400
    assert left()==4
    assert '£170.00' in client.get(orders+'?customer=two&print=1').text
    assert '£349.00' in client.get(orders+'?customer=two').text
    assert post(orders,**dict(special,revision=2,line_version='1'))==303 and left()==5
    client.cookies.set('bb_shop_rose','staff')
    assert client.get(label).status_code==403
    client.cookies.set('bb_shop_rose','owner')
    print('Stock lines and label checks passed')
    guide='/shop/rose/guide/'
    stock=guide+'stock'
    pay=guide+'payments'
    switch='/admin/advanced/preview'
    assert 'Set up your stock' in client.get('/shop/rose?tab=overview').text
    assert client.get(pay).status_code==403
    assert client.get(stock).status_code==200
    assert post(stock,step=1,revision=0,action='next')==303
    assert post(stock,step=1,revision=0,action='next')==409
    assert post(stock,step=2,revision=1,action='pause')==303
    assert 'Step 2 of 5' in client.get(stock).text
    assert 'Set up your stock' not in client.get('/shop/rose?tab=overview').text
    assert 'Paused at step 2' in client.get('/admin/advanced').text
    assert post(switch,id=row['id'],revision=2,preview='yes')==303
    assert client.get('/shop/lily/guide/payments').status_code==403
    client.cookies.set('bb_shop_rose','staff')
    assert client.get(stock).status_code==403 and client.get(pay).status_code==403
    assert post(pay,step=1,revision=0,action='next',method='later')==403
    client.cookies.set('bb_shop_rose','owner')
    assert post(pay,step=3,revision=0,action='next',deposit='percent',amount='110')==400
    assert post(pay,step=2,revision=0,action='next',fee='some',fee_foreign='20')==400
    for n,answers in enumerate([dict(method='both'),dict(fee='some',fee_type='25',credit='yes'),
                               dict(deposit='percent',amount='50'),dict(week='yes',custom="yes",reminder_days=5,when='after')],1):
        assert f'Step {n} of 5' in client.get(pay).text
        assert post(pay,step=n,revision=n-1,action='next',**answers)==303
    assert '£25.00' in client.get(pay).text
    assert post(pay,step=5,revision=4,action='test')==303
    assert '£750.00' in client.get(pay+'?tested=1').text
    assert post(pay,step=5,revision=5,action='finish')==303
    assert '5/5 steps reviewed' in client.get('/admin/advanced').text
    assert post(switch,id=row['id'],revision=3,preview='no')==303
    assert client.get(pay).status_code==403
    assert post(switch,id=row['id'],revision=4,preview='yes')==303
    assert '£25.00' in client.get(pay).text
    assert post(pay,step=5,revision=6,action='finish')==409
    assert post(pay,step=3,revision=8,action='next',review='yes',deposit='fixed',amount='300')==303
    assert 'Step 5 of 5' in client.get(pay).text
    assert '£1,175.00' in client.get(pay+'?tested=1').text
    assert post(stock,step=2,revision=2,action='next')==303
    for n in (3,4,5):
        assert post(stock,step=n,revision=n,action='finish' if n==5 else 'next')==303
    assert 'Stock walkthrough · 5/5' in client.get('/admin/advanced').text
    print('Guided setup checks passed')
    from app import payments as pm
    from app import checkout
    from unittest.mock import patch
    import hashlib,hmac,json
    desk='/shop/rose/payments'
    gate='/admin/advanced/payments'
    savepay=desk+'/settings'
    setup='/shop/rose/onboarding?step=visits'
    assert client.get(desk).status_code==403
    assert 'Do you charge for appointments?' not in client.get(setup).text
    assert post(gate,id=row['id'],revision=5,enable='yes',confirm='yes')==303
    assert 'Do you charge for appointments?' in client.get(setup).text
    assert 'Appointments are free' in client.get(desk).text
    client.cookies.set('bb_shop_rose','staff')
    assert client.get(desk).status_code==403
    client.cookies.set('bb_shop_rose','owner')
    assert post(pay,step=1,revision=10,action='next',method='offline')==303
    assert post(pay,step=5,revision=11,action='finish')==303
    publish=dict(revision=12,operation='publish',terms='Pay by bank transfer. Refundable until 48 hours before.',confirm='yes')
    assert post(savepay,**publish)==303
    assert 'Booking fees on' in client.get(desk).text
    assert '£25.00' in client.get('/book/rose').text
    with m.transaction() as c:
        c.execute("UPDATE shops SET auto_confirm=1 WHERE id='rose'")
        c.execute("INSERT INTO types(id,shop_id,name,duration) VALUES('free','rose','Free fitting',60)")
        shop=c.execute("SELECT * FROM shops WHERE id='rose'").fetchone()
        day=next(dt for n in range(2,15) if m.slots(c,shop,'type',dt:=(pm.today()+timedelta(days=n)).isoformat()))
        tm=m.slots(c,shop,'type',day)[0]
        ticket=pm.quote(pm.policy(c,'rose'),'type')
    def book(kind,customer,**kw):
        with TestClient(m.app,follow_redirects=False) as guest:
            return guest.post('/book/rose',data=dict(name='Test Bride',email=customer+'@example.org',phone='0123456789',privacy='on',
                        csrf=m.public_token('/book/rose'),type_id=kind,date=day,time=tm,**kw))
    assert book('type','two').status_code==400
    assert book('type','two',quote_type=ticket,accept_fee='yes').status_code==303
    with m.connect() as c:
        f=c.execute(pm.VISITS).fetchone()
        assert f['paid']==0 and f['amount']==2500 and f['status']=='requested'
    cash=dict(kind='visit',target=f['visit'],revision=0,method='Cash',value='25',action='payment',confirm='yes',receipt='yes')
    assert post(gate,id=row['id'],revision=6,enable='no',confirm='yes')==400
    assert post('/shop/rose/appointment-action',id=f['visit'],action='confirmed')==400
    assert post(desk,**dict(cash,value='26'))==400
    assert post(desk,**cash)==303 and post(desk,**cash)==409
    with m.connect() as c:
        assert c.execute(pm.VISITS).fetchone()['status']=='confirmed'
        rev=c.execute("SELECT revision FROM bridal_orders WHERE bride_id='two'").fetchone()[0]
    credit=dict(kind='order',target='two',visit=f['visit'],action='credit',confirm='yes')
    assert post(desk,**credit,revision=rev)==303
    assert post(desk,**credit,revision=rev+1)==400
    due=(pm.today()+timedelta(days=7)).isoformat()
    plan=dict(kind='order',target='two',action='plan',confirm='yes',due_day=due,revision=rev+1)
    assert post(desk,**plan,due_amount='10')==400
    assert post(desk,**plan,due_amount='294')==303
    with m.transaction() as c:
        pm.reminders(c)
        pm.reminders(c)
        assert c.execute("SELECT count(*) FROM outbox WHERE category='dress-reminder'").fetchone()[0]==1
    assert post(desk,**dict(cash,kind='order',target='two',value=294,revision=rev+2))==303
    assert post(desk,**dict(cash,kind='order',target='two',value=10,revision=rev+3,action='refund'))==303
    assert post(desk,**dict(cash,kind='order',target='two',value=10,revision=rev+4))==303
    assert post(savepay,operation='free',revision=13)==303
    assert 'data-terms' not in client.get('/book/rose').text
    assert book('free','freebride').status_code==303
    with m.connect() as c:
        assert c.execute("SELECT status FROM appointments WHERE type_id='free'").fetchone()[0]=='confirmed'
        assert c.execute('SELECT count(*) FROM booking_fees').fetchone()[0]==1
        assert not c.execute("SELECT 1 FROM outbox WHERE category='dress-reminder' AND status='queued'").fetchone()
    # No network or real credentials: exercise card flow and signed Connect callbacks.
    assert post(pay,step=1,revision=14,action='next',method='online')==303
    assert post(pay,step=2,revision=15,action='next',fee='all',flat='25')==303
    assert post(pay,step=5,revision=16,action='finish')==303
    assert post(savepay,**dict(publish,revision=17))==400
    with patch.object(checkout,'BASE','https://testserver'), patch.dict(os.environ,IVORY_STRIPE_KEY='sk_test_mock',IVORY_CONNECT_SECRET='whsec_mock',IVORY_CONNECT_ACCOUNTS='{"rose":"acct_Rose"}'):
        assert post(savepay,**dict(publish,revision=17))==303
        with m.connect() as c:
            ticket=pm.quote(pm.policy(c,'rose'),'type')
            # The test boutique closes on Mondays.
            visit_day=pm.today()+timedelta(days=9)
            if visit_day.weekday()==0:
                visit_day+=timedelta(days=1)
            day=visit_day.isoformat()
            tm=m.slots(c,shop,'type',day)[0]
        response=book('type','online',accept_fee='yes',quote_type=ticket)
        assert response.status_code==303 and 'Continue to payment' in client.get(response.headers['location']).text
        with m.connect() as c:
            f=c.execute(pm.VISITS+" WHERE f.method='online'").fetchone()
        link='/pay/'+f['token']
        assert client.get(link).status_code==200
        with patch.object(checkout,'create_session',return_value={'id':'cs_mock','url':'https://checkout.stripe.com/example'}) as create_session:
            for _ in range(2):
                assert client.post(link,data={'csrf':m.public_token(link)}).status_code==303
            assert create_session.call_count==1
        event=dict(type='checkout.session.completed',livemode=False,account='acct_Rose',data={'object':dict(
            id='cs_mock',client_reference_id=f['visit'],currency='gbp',payment_status='paid',amount_total=2500)})
        def hook(event,key=b'whsec_mock'):
            ts=str(m.now())
            body=json.dumps(event).encode()
            sig=hmac.new(key,ts.encode()+b'.'+body,hashlib.sha256).hexdigest()
            return client.post('/stripe/connected',content=body,headers={'stripe-signature':f't={ts},v1={sig}'}).status_code
        assert hook(event,b'wrong')==400
        assert hook(dict(event,account='acct_Another'))==400
        assert hook(event)==hook(event)==200
        with m.connect() as c:
            assert c.execute("SELECT count(*) FROM shop_payments WHERE method='Stripe'").fetchone()[0]==1
            assert c.execute(pm.VISITS+" WHERE f.method='online'").fetchone()['status']=='confirmed'
    assert post(gate,id=row['id'],revision=6,enable='no',confirm='yes')==303
    assert client.get(desk).status_code==403 and client.get(pay).status_code==403
    print('Payment checks passed')
    print('Orders and supplier checks passed')
    assert post(admin,id=row['id'],revision=7,operation='disable',confirm='yes')==303
    assert client.get(path).status_code==403
    assert client.get(pay).status_code==403 and client.get(stock).status_code==403
    assert move('Delivery',8,1)==403
    assert client.get(orders).status_code==403
    with m.connect() as c:
        assert c.execute('SELECT count(*) FROM inventory_moves WHERE item_id=?',(item['id'],)).fetchone()[0]==13
        assert not c.execute('SELECT 1 FROM invoices').fetchone()
    print('Inventory checks passed')
