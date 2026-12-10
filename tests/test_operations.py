import csv,io,json,os,sqlite3,zipfile
from datetime import timedelta
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from app import main,store,booking,mail,backups
from app.profiles import save_profile,profile
from app.working import reassign,staff_intervals
from test_service import service,csrf,send,owner,free_day,make_booking,set_password,P,named_login,shop_type
ROOT='/admin/shops/willow'


def add_staff(db,shop_id,ident='stylist',role='staff'):
 db.execute('INSERT INTO users(id,email,name,role,shop_id,created,password) VALUES(?,?,?,?,?,?,?)',(ident,ident+'@example.com',ident.title(),role,shop_id,store.now(),store.password_hash(P)))
 return ident


def hours_form(start='10:00',end='16:00',lunch=True):
 d={}
 for n in range(7):d.update({f'work{n}':'on',f'from{n}':start,f'to{n}':end,f'break_from{n}':'12:00' if lunch else '',f'break_to{n}':'13:00' if lunch else ''})
 return d


def test_staff_shift_break_and_public_available_times(service):
 c,path=service;u=owner('willow')
 r=send(c,ROOT+'/staff-schedule',{'id':u['id'],**hours_form()},ROOT+'?tab=settings');assert r.status_code==303,r.text
 with store.connect() as db:s,t=shop_type(db);times=booking.slots(db,s,t['id'],free_day(),u['id'])
 assert '10:00' in times;assert '09:00' not in times;assert '11:00' not in times;assert '12:00' not in times;assert '13:00' in times;assert '15:00' not in times
 public=c.get('/book/willow/availability',params={'type_id':t['id'],'date':free_day(),'staff_id':u['id']}).json()['times'];assert public==times


def test_staff_holiday_partial_absence_and_removal(service):
 c,path=service;u=owner('willow');day=free_day()
 data={'id':u['id'],'from_date':day,'to_date':day,'from_time':'09:00','to_time':'11:00','reason':'Appointment'}
 assert send(c,ROOT+'/staff-off',data,ROOT).status_code==303
 with store.connect() as db:
  s,t=shop_type(db);assert not booking.available(db,s,t['id'],day,'09:00',u['id']);assert booking.available(db,s,t['id'],day,'11:00',u['id']);ident=db.execute('SELECT id FROM staff_time_off').fetchone()[0]
 assert send(c,ROOT+'/staff-off',{'remove':ident},ROOT).status_code==303
 assert send(c,ROOT+'/staff-off',{**data,'all_day':'on'},ROOT).status_code==303
 with store.connect() as db:s,t=shop_type(db);assert not booking.slots(db,s,t['id'],day,u['id'])
 page=c.get(ROOT+'?tab=diary&view=day&date='+day);assert 'Not working' in page.text


def test_holiday_and_shift_changes_refuse_existing_visits(service):
 c,path=service;ident=make_booking();u=owner('willow')
 with store.connect() as db:a=db.execute('SELECT * FROM appointments WHERE id=?',(ident,)).fetchone()
 r=send(c,ROOT+'/staff-off',{'id':u['id'],'from_date':a['date'],'to_date':a['date'],'all_day':'on'},ROOT);assert r.status_code==400;assert 'conflicts' in r.text
 r=send(c,ROOT+'/staff-schedule',{'id':u['id'],**hours_form()},ROOT);assert r.status_code==400
 with store.connect() as db:
  assert db.execute('SELECT count(*) FROM staff_time_off').fetchone()[0]==0;assert db.execute('SELECT count(*) FROM staff_schedules').fetchone()[0]==0
  assert db.execute('SELECT staff_id FROM appointments WHERE id=?',(ident,)).fetchone()[0]==u['id']


def test_last_owner_guard_allows_handover_only_after_replacement(service):
 c,path=service;u=owner('willow')
 for data in [{'action':'toggle'},{'action':'edit','role':'staff','name':u['name'],'email':u['email']}]:
  r=send(c,'/admin/user',{'id':u['id'],**data},'/admin?tab=accounts');assert r.status_code==400;assert 'last active owner' in r.text
 with store.transaction() as db:add_staff(db,u['shop_id'],'replacement','owner')
 assert send(c,'/admin/user',{'id':u['id'],'action':'edit','role':'staff','name':u['name'],'email':u['email']},'/admin?tab=accounts').status_code==303
 assert send(c,'/admin/user',{'id':u['id'],'action':'toggle'},'/admin?tab=accounts').status_code==303


def test_admin_disable_stylist_requires_reassignment(service):
 c,path=service;ident=make_booking();u=owner('willow')
 with store.transaction() as db:
  add_staff(db,u['shop_id']);db.execute('UPDATE appointments SET staff_id=? WHERE id=?',('stylist',ident))
 r=send(c,'/admin/user',{'id':'stylist','action':'toggle'},'/admin?tab=accounts');assert r.status_code==400;assert 'Reassign' in r.text
 r=send(c,'/admin/reassign',{'source_id':'stylist','target_id':u['id'],'confirm':'on'},'/admin?tab=accounts');assert r.status_code==303,r.text
 assert send(c,'/admin/user',{'id':'stylist','action':'toggle'},'/admin?tab=accounts').status_code==303
 with store.connect() as db:
  assert db.execute('SELECT staff_id FROM appointments WHERE id=?',(ident,)).fetchone()[0]==u['id'];assert db.execute('SELECT active FROM users WHERE id=?',('stylist',)).fetchone()[0]==0
  assert db.execute("SELECT count(*) FROM outbox WHERE subject='Your bridal stylist has been updated'").fetchone()[0]==1


def test_reassignment_is_atomic_if_one_visit_conflicts(service):
 c,path=service;first=make_booking();u=owner('willow')
 with store.transaction() as db:
  add_staff(db,u['shop_id']);s,t=shop_type(db)
  second=booking.create_booking(db,s,{'type_id':t['id'],'date':free_day(),'time':'14:00','name':'Second bride','email':'second@example.com','phone':'07700900111','staff_id':u['id']},actor=u)
  other=booking.create_booking(db,s,{'type_id':t['id'],'date':free_day(),'time':'14:00','name':'Other bride','email':'other@example.com','phone':'07700900111','staff_id':'stylist'},actor=u)
 r=send(c,'/admin/reassign',{'source_id':u['id'],'target_id':'stylist','confirm':'on'},'/admin?tab=accounts');assert r.status_code==400;assert 'No visits have been moved' in r.text
 with store.connect() as db:
  assert db.execute('SELECT staff_id FROM appointments WHERE id=?',(first,)).fetchone()[0]==u['id'];assert db.execute('SELECT staff_id FROM appointments WHERE id=?',(second,)).fetchone()[0]==u['id']
  assert db.execute("SELECT count(*) FROM outbox WHERE subject='Your bridal stylist has been updated'").fetchone()[0]==0


def test_complete_exports_profiles_zero_values_and_empty_headers(service):
 c,path=service;ident=make_booking()
 with store.transaction() as db:
  a=db.execute('SELECT * FROM appointments WHERE id=?',(ident,)).fetchone();save_profile(db,a['bride_id'],a['shop_id'],{'budget':'1800','size':'14','style':'=Formula','journey':'Shortlisting','postcode':'M1 1AA','sms_opt_in':'on'});db.execute('UPDATE appointments SET prep=? WHERE id=?',(json.dumps({'gowns_ready':True}),ident))
 row=next(csv.DictReader(io.StringIO(c.get(ROOT+'/export/brides').text)))
 assert row['budget']=='1800';assert row['size']=='14';assert row['style']=="'=Formula";assert row['journey']=='Shortlisting';assert row['postcode']=='M1 1AA';assert 'password' not in row
 visit=next(csv.DictReader(io.StringIO(c.get(ROOT+'/export/appointments').text)));assert visit['gowns_ready']=='True';assert visit['revision']=='0'
 empty=c.get('/admin/shops/rose/export/brides');assert 'budget' in empty.text.splitlines()[0];assert len(empty.text.splitlines())==1
 allrows=list(csv.DictReader(io.StringIO(c.get('/admin/export?kind=users').text)));assert next(r for r in allrows if r['id']==a['bride_id'])['budget']=='1800'


def test_new_staff_controls_reject_other_shop_and_staff_role(service):
 c,path=service;u=owner('willow');foreign=owner('rose')
 assert send(c,ROOT+'/staff-schedule',{'id':foreign['id'],**hours_form()},ROOT).status_code==404
 assert send(c,ROOT+'/staff-off',{'id':foreign['id'],'from_date':free_day(),'to_date':free_day(),'all_day':'on'},ROOT).status_code==404
 with store.transaction() as db:add_staff(db,u['shop_id'])
 with TestClient(main.app,base_url='https://testserver') as stylist:
  assert named_login(stylist,'willow','stylist@example.com').status_code==303
  assert send(stylist,'/shop/willow/staff-schedule',{'id':'stylist',**hours_form()},'/shop/willow').status_code==403
  assert stylist.post('/admin/backup-check',follow_redirects=False).status_code==303


def test_v2_to_v3_keeps_stored_profiles_secrets_and_bookings(service):
 c,path=service;ident=make_booking();key=(path/'secret.key').read_bytes()
 with store.transaction() as db:db.execute('PRAGMA user_version=2');s,t=shop_type(db);db.execute("UPDATE types SET colour='plum' WHERE id=?",(t['id'],));before=dict(db.execute('SELECT * FROM appointments WHERE id=?',(ident,)).fetchone())
 from app.migrations import migrate
 migrate(store.connect,path);migrate(store.connect,path)
 with store.connect() as db:
  assert dict(db.execute('SELECT * FROM appointments WHERE id=?',(ident,)).fetchone())==before
  assert db.execute('SELECT colour FROM types WHERE id=?',(t['id'],)).fetchone()[0]=='plum'
 assert (path/'secret.key').read_bytes()==key;assert len(list((path/'backups').glob('schema-v2-before-v3-*.sqlite3')))==1


def test_verified_backup_restores_application_login_profiles_and_smtp(service,monkeypatch):
 c,path=service;ident=make_booking();u=owner('willow');set_password(u['id'])
 with store.transaction() as db:
  a=db.execute('SELECT * FROM appointments WHERE id=?',(ident,)).fetchone();save_profile(db,a['bride_id'],a['shop_id'],{'budget':'1750','style':'Lace'})
  store.put(db,'smtp',{'enabled':True,'password':store.cipher().encrypt(b'test-only-smtp-password').decode()})
 archive,result=backups.create_backup();assert result['status']=='verified';assert result['smtp_decryption']=='checked'
 restored=path.parent/(path.name+'-restored');backups.staged_restore(archive,restored)
 with monkeypatch.context() as m:
  for module in (store,main,booking,mail):m.setattr(module,'DATA',restored)
  with TestClient(main.app,base_url='https://testserver') as recovered:
   response=send(recovered,'/login',{'email':store.ADMIN,'password':P});assert response.status_code==303
   assert recovered.get('/admin').status_code==200;assert '1750' in recovered.get(ROOT+'?tab=brides&bride='+a['bride_id']).text
   assert named_login(recovered,'willow',u['email']).status_code==303;assert 'Willow Bridal' in recovered.get('/shop/willow').text
   with store.connect() as db:
    smtp=store.settings(db,'smtp');assert store.cipher().decrypt(smtp['password'].encode())==b'test-only-smtp-password'
    assert db.execute('SELECT count(*) FROM appointments').fetchone()[0]==1
 assert (path/'bridebook.sqlite3').is_file()


def test_admin_recovery_check_preserves_live_records(service):
 c,path=service;make_booking()
 with store.connect() as db:before=[tuple(r) for r in db.execute('SELECT * FROM appointments')]
 r=send(c,'/admin/backup-check',{},'/admin?tab=system');assert r.status_code==303,r.text
 with store.connect() as db:
  assert [tuple(r) for r in db.execute('SELECT * FROM appointments')]==before;health=store.settings(db,'backup_health');assert health['status']=='verified';assert health['counts']['appointments']==1
 assert not list((path/'backups').glob('recovery-check-*.zip'));assert not list((path/'backups').glob('restore-check-*'))


def test_scheduler_catchup_once_per_day_retention_and_failure(service,monkeypatch):
 c,path=service
 with store.transaction() as db:store.put(db,'backup_schedule',{'enabled':True,'time':'00:00','keep':1})
 manual,_=backups.create_backup();old,_=backups.create_backup(prefix='scheduled');backups.tick();backups.tick()
 assert len(list((path/'backups').glob('scheduled-*.zip')))==1;assert manual.is_file();assert not old.exists()
 with store.transaction() as db:
  health=store.settings(db,'backup_health');health.pop('last_schedule_day');store.put(db,'backup_health',health)
 def failed(*args,**kwargs):raise OSError('test failure')
 monkeypatch.setattr(backups,'create_backup',failed);backups.tick()
 with store.connect() as db:health=store.settings(db,'backup_health');assert health['status']=='failed';assert health['last_success']
 assert len(list((path/'backups').glob('scheduled-*.zip')))==1


def test_backup_checks_detect_corruption_missing_images_and_bad_key(service):
 c,path=service;archive,_=backups.create_backup();restored=path/'backups'/'test-corrupt';backups.staged_restore(archive,restored)
 (restored/'secret.key').write_bytes(b'bad key')
 with pytest.raises(ValueError):backups.inspect_restored(restored)
 # A referenced image must be present before a backup can be verified.
 with store.transaction() as db:
  s,t=shop_type(db);db.execute("INSERT INTO dresses(id,shop_id,name,image) VALUES('missing-gown',?,'Missing','missing.jpg')",(s['id'],))
 with pytest.raises(ValueError,match='missing an uploaded'):backups.create_backup()


def test_recovery_rejects_zip_traversal_and_existing_destination(service):
 c,path=service;archive=path/'unsafe.zip'
 with zipfile.ZipFile(archive,'w') as z:
  z.writestr('bridebook.sqlite3',b'');z.writestr('secret.key',b'');z.writestr('../outside',b'bad')
 target=path/'backups'/'bad-restore'
 with pytest.raises(ValueError):backups.staged_restore(archive,target)
 assert not target.exists();assert not (path/'outside').exists()
 target.mkdir()
 with pytest.raises(FileExistsError):backups.staged_restore(archive,target)


def test_recovery_check_waits_for_backup_lock_without_recording_failure(service):
 c,path=service
 with backups.locked(path):
  r=send(c,'/admin/backup-check',{},'/admin?tab=system');assert r.status_code==400;assert 'Another backup' in r.text
 with store.connect() as db:assert store.settings(db,'backup_health',{}).get('status')!='failed'
