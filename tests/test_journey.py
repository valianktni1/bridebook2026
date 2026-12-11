from datetime import timedelta
import json
from fastapi.testclient import TestClient
from test_service import service,make_booking,owner,set_password,login,send,csrf
from app import store,main,booking,journey

def test_order_scoping_balance_and_concurrent_edit(service):
 c,_=service;ident=make_booking()
 with store.connect() as db:a=db.execute('SELECT * FROM appointments WHERE id=?',(ident,)).fetchone();bid=a['bride_id']
 url='/admin/shops/willow/gown-order';page='/admin/shops/willow?tab=brides&bride='+bid
 data={'bride_id':bid,'stage':'Ordered','reference':'O-001','total':'1500.00','paid':'500','revision':'0','expected':booking.today().isoformat(),'order_notes':'private alterations'}
 assert send(c,url,data,page).status_code==303
 with store.connect() as db:
  order=journey.order_for(db,a['shop_id'],bid);assert order['total']-order['paid']==100000
 assert send(c,url,data,page).status_code==400
 assert send(c,url,{**data,'revision':'1','paid':'1700'},page).status_code==400
 assert send(c,'/admin/shops/rose/gown-order',data,'/admin/shops/rose').status_code==404
 assert c.get(page).status_code==200
 assert 'Check gown arrival' in c.get('/admin/shops/willow').text

def test_bride_self_service_scope_and_conflict_rollback(service):
 c,_=service;ident=make_booking()
 with store.connect() as db:a=dict(db.execute('SELECT * FROM appointments WHERE id=?',(ident,)).fetchone());u=dict(db.execute('SELECT * FROM users WHERE id=?',(a['bride_id'],)).fetchone());s=dict(db.execute('SELECT * FROM shops WHERE id=?',(a['shop_id'],)).fetchone())
 set_password(u['id']);other=make_booking('rose','other')
 with TestClient(main.app,base_url='https://testserver') as bride:
  assert login(bride,u['email']).status_code==303
  assert bride.get('/bride/move/'+other).status_code==404
  assert bride.get('/bride/move/'+ident).status_code==200
  r=send(bride,'/bride/move/'+ident,{'date':a['date'],'time':'03:00','staff_notes':'injected','guests':'1'},'/bride/move/'+ident);assert r.status_code==400
  with store.connect() as db:
   unchanged=db.execute('SELECT * FROM appointments WHERE id=?',(ident,)).fetchone();assert unchanged['time']==a['time'];assert unchanged['staff_notes']!='injected'
   choices=booking.slots(db,s,a['type_id'],a['date'],'any',ident)
  r=send(bride,'/bride/move/'+ident,{'date':a['date'],'time':choices[-1],'guests':'0','status':'cancelled'},'/bride/move/'+ident);assert r.status_code==303
  with store.connect() as db:assert db.execute('SELECT status FROM appointments WHERE id=?',(ident,)).fetchone()[0]=='requested'
  r=send(bride,'/bride/profile',{'wedding':'2027-08-01','budget':'Up to £2000','journey':'Found her dress','followup_date':'2000-01-01'},'/bride');assert r.status_code==303
  with store.connect() as db:
   p=journey.profile(db,u['id']);assert p['budget']=='Up to £2000';assert p['journey']=='Exploring';assert not p.get('followup_date')

def test_notice_period_enforced_server_side(service):
 c,_=service;ident=make_booking()
 with store.connect() as db:a=dict(db.execute('SELECT * FROM appointments WHERE id=?',(ident,)).fetchone());u=dict(db.execute('SELECT * FROM users WHERE id=?',(a['bride_id'],)).fetchone())
 set_password(u['id'])
 with store.transaction() as db:store.put(db,'workflow:'+a['shop_id'],{'change_hours':72})
 # The factory books within the next two or three days. Move its date into the cutoff to test both actions.
 with store.transaction() as db:db.execute('UPDATE appointments SET date=?,time=? WHERE id=?',((booking.today()+timedelta(days=1)).isoformat(),'12:00',ident))
 with TestClient(main.app,base_url='https://testserver') as bride:
  login(bride,u['email']);assert bride.get('/bride/move/'+ident).status_code==400
  assert send(bride,'/bride/cancel',{'id':ident},'/bride').status_code==400

def test_followup_idempotent_private_notes_not_sent(service):
 c,_=service;ident=make_booking()
 with store.transaction() as db:
  a=db.execute('SELECT * FROM appointments WHERE id=?',(ident,)).fetchone();journey.save_profile(db,a['bride_id'],a['shop_id'],{'followup_date':booking.today().isoformat(),'followup_done':'off','followup_note':'DO NOT EMAIL THIS'})
  store.put(db,'workflow:'+a['shop_id'],{'followup_email':True});journey.workflow_tick(db);journey.workflow_tick(db)
  rows=db.execute("SELECT * FROM outbox WHERE category='followup'").fetchall();assert len(rows)==1;assert 'DO NOT EMAIL THIS' not in rows[0]['body']
  journey.save_profile(db,a['bride_id'],a['shop_id'],{'followup_done':'on'});assert journey.profile(db,a['bride_id'])['followup_done'] is True

def test_expired_offer_cancels_undelivered_invitation(service):
 c,_=service;ident=make_booking()
 with store.transaction() as db:
  a=db.execute('SELECT * FROM appointments WHERE id=?',(ident,)).fetchone();w=store.uid();oid=store.uid();db.execute('INSERT INTO waitlist(id,shop_id,user_id,created) VALUES(?,?,?,?)',(w,a['shop_id'],a['bride_id'],store.now()));db.execute("INSERT INTO waitlist_offers VALUES(?,?,?,?,?,?,'offered')",(oid,a['shop_id'],w,ident,1,2));store.queue(db,'example@example.com','Offer','Body',a['shop_id'],a['bride_id'],category='wait-offer:'+oid);journey.workflow_tick(db)
  assert db.execute('SELECT status FROM waitlist_offers WHERE id=?',(oid,)).fetchone()[0]=='expired';assert db.execute('SELECT status FROM outbox WHERE category=?',('wait-offer:'+oid,)).fetchone()[0]=='cancelled'

def test_gown_dates_and_metadata(service):
 c,_=service;url='/admin/shops/willow/dress';page='/admin/shops/willow?tab=dresses'
 data={'name':'Test gown','price':'1200','size':'14','colour':'Ivory','location':'Rail B','stock_kind':'Sample sale','unavailable_from':'2027-01-01','unavailable_until':'2027-01-10'}
 assert send(c,url,data,page).status_code==303
 with store.connect() as db:
  d=dict(db.execute("SELECT * FROM dresses WHERE name='Test gown'").fetchone());assert d['colour']=='Ivory';assert not journey.gown_info(d,'2027-01-05')['sample_available'];assert journey.gown_info(d,'2027-01-11')['sample_available']
 assert send(c,url,{**data,'unavailable_until':'2026-01-01'},page).status_code==400

def test_cancellation_offer_accepts_once_and_respects_owner_scope(service):
 c,_=service;ident=make_booking()
 with store.transaction() as db:
  a=dict(db.execute('SELECT * FROM appointments WHERE id=?',(ident,)).fetchone());db.execute("UPDATE appointments SET status='cancelled' WHERE id=?",(ident,))
  wid=store.uid();db.execute('INSERT INTO waitlist(id,shop_id,user_id,created,type_id,from_date,to_date,guests) VALUES(?,?,?,?,?,?,?,?)',(wid,a['shop_id'],a['bride_id'],store.now(),a['type_id'],a['date'],a['date'],1))
  u=dict(db.execute('SELECT * FROM users WHERE id=?',(a['bride_id'],)).fetchone())
 data={'wait_id':wid,'visit_id':ident}
 assert send(c,'/admin/shops/rose/offer-slot',data,'/admin/shops/rose').status_code==404
 assert send(c,'/admin/shops/willow/offer-slot',data,'/admin/shops/willow').status_code==303
 assert send(c,'/admin/shops/willow/offer-slot',data,'/admin/shops/willow').status_code==400
 with store.connect() as db:offer=dict(db.execute('SELECT * FROM waitlist_offers WHERE wait_id=?',(wid,)).fetchone())
 set_password(u['id'])
 with TestClient(main.app,base_url='https://testserver') as bride:
  login(bride,u['email']);assert 'A space has opened up.' in bride.get('/bride').text
  assert send(bride,'/bride/accept-offer',{'id':offer['id']},'/bride').status_code==303
  assert send(bride,'/bride/accept-offer',{'id':offer['id']},'/bride').status_code==400
 with store.connect() as db:
  assert db.execute('SELECT status FROM waitlist WHERE id=?',(wid,)).fetchone()[0]=='booked'
  assert db.execute('SELECT count(*) FROM appointments WHERE bride_id=?',(u['id'],)).fetchone()[0]==2
