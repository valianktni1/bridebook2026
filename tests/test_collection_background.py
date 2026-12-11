import asyncio
from starlette.requests import Request
from test_service import service,owner,send
from test_collection_import import URL,scan_fixture
from app import main,store,collection_import as imp

def records():
 with store.connect() as c:
  shop=dict(c.execute("SELECT * FROM shops WHERE slug='willow'").fetchone())
  actor=dict(c.execute("SELECT * FROM users WHERE role='admin'").fetchone())
 return shop,actor

def queue(shop,actor,url=URL,force=False):
 with store.transaction() as c:
  store.put(c,'collection-site:'+shop['id'],url)
  return imp.enqueue(c,shop,actor,url,force=force)

def state(shop):
 with store.connect() as c:return imp.job_status(c,shop['id'])

def test_settings_response_returns_before_scan_and_setup_remains_available(service,monkeypatch):
 c,_=service;shop,actor=records();scan_fixture(monkeypatch)
 original=imp.scan;calls=[]
 def work(url):calls.append(url);return original(url)
 monkeypatch.setattr(imp,'scan',work)
 fields={'name':shop['name'],'email':shop['email'],'rooms':'2','buffer':'15','website':URL,'open1':'on','from1':'09:00','to1':'17:00'}
 async def form(request):return fields
 monkeypatch.setattr(main,'form',form)
 request=Request({'type':'http','method':'POST','path':'/admin/shops/willow/settings','headers':[],'query_string':b''})
 request.state.user=actor;request.state.portal_shop=shop;request.state.return_setup='details'
 response=asyncio.run(main.shop_settings(request))
 assert response.status_code==303 and response.background is not None
 assert calls==[] and state(shop)['state']=='pending'
 status=c.get('/admin/shops/willow/collection-import/status').json()
 assert status['state']=='pending'
 # The owner can work through other steps before the network work starts/completes.
 for step in ['visits','team','collection']:
  page=c.get('/admin/shops/willow/onboarding?step='+step)
  assert page.status_code==200 and 'data-collection-job' in page.text
  assert 'data-auto-preview="0"' in page.text
 asyncio.run(response.background())
 assert calls==[URL] and state(shop)['state']=='ready'
 assert state(shop)['dresses']==1 and state(shop)['designers']==1
 assert 'Review what we found' in c.get('/admin/shops/willow/onboarding?step=collection').text
 with store.connect() as db:assert db.execute('SELECT count(*) FROM dresses').fetchone()[0]==0


def test_unchanged_website_does_not_repeat_pending_ready_or_used_previews(service,monkeypatch):
 c,_=service;shop,actor=records();scan_fixture(monkeypatch)
 task=queue(shop,actor)
 assert queue(shop,actor) is None
 asyncio.run(task())
 assert queue(shop,actor) is None
 with store.transaction() as db:store.put(db,'collection-preview:'+shop['id'],{})
 assert queue(shop,actor) is None
 assert state(shop)['state']=='idle'


def test_older_scan_cannot_overwrite_changed_website(service,monkeypatch):
 c,_=service;shop,actor=records();scan_fixture(monkeypatch);original=imp.scan;next_task=[]
 first=queue(shop,actor)
 def change_website(url):
  result=original(url)
  next_task.append(queue(shop,actor,'https://second.example/'))
  return result
 monkeypatch.setattr(imp,'scan',change_website)
 asyncio.run(first())
 assert state(shop)['website']=='https://second.example/' and state(shop)['state']=='pending'
 with store.connect() as db:assert imp.preview(db,shop['id'])=={}
 monkeypatch.setattr(imp,'scan',original)
 asyncio.run(next_task[0]())
 with store.connect() as db:assert imp.preview(db,shop['id'])['website']=='https://second.example/'


def test_clearing_website_discards_in_flight_results(service,monkeypatch):
 c,_=service;shop,actor=records();scan_fixture(monkeypatch);original=imp.scan
 task=queue(shop,actor)
 def clear_website(url):
  result=original(url)
  with store.transaction() as db:
   store.put(db,'collection-site:'+shop['id'],'');imp.invalidate(db,shop['id'])
  return result
 monkeypatch.setattr(imp,'scan',clear_website)
 asyncio.run(task())
 assert state(shop)['state']=='idle'
 with store.connect() as db:assert imp.preview(db,shop['id'])=={}


def test_interrupted_scan_can_be_retried_without_blocking_settings(service,monkeypatch):
 c,_=service;shop,actor=records();scan_fixture(monkeypatch)
 old=queue(shop,actor)
 with store.transaction() as db:
  record=store.settings(db,'collection-job:'+shop['id']);record['created']=store.now()-91
  store.put(db,'collection-job:'+shop['id'],record)
 assert state(shop)['state']=='failed'
 retry=queue(shop,actor,force=True);assert retry is not None
 asyncio.run(old());assert state(shop)['state']=='pending'
 asyncio.run(retry());assert state(shop)['state']=='ready'


def test_failed_or_busy_scan_has_friendly_status_and_can_retry(service,monkeypatch):
 c,_=service;shop,actor=records()
 monkeypatch.setattr(imp,'scan',lambda url:(_ for _ in ()).throw(RuntimeError('private internal failure detail')))
 asyncio.run(queue(shop,actor)())
 result=c.get('/admin/shops/willow/collection-import/status').json()
 assert result['state']=='failed' and 'private internal' not in result['message']
 class Busy:
  def acquire(self,blocking):return False
  def release(self):raise AssertionError('No slot was acquired')
 monkeypatch.setattr(imp,'SCAN_SLOTS',Busy())
 asyncio.run(queue(shop,actor,force=True)())
 assert state(shop)['state']=='failed' and 'busy' in state(shop)['message']


def test_status_is_scoped_and_staff_cannot_read_other_collection_jobs(service,monkeypatch):
 from fastapi.testclient import TestClient
 from test_service import login,set_password,P
 c,_=service;shop,actor=records();queue(shop,actor)
 assert c.get('/admin/shops/rose/collection-import/status').json()['state']=='idle'
 u=owner('willow');set_password(u['id'])
 with TestClient(main.app,base_url='https://testserver') as client:
  login(client,u['email'])
  assert client.get('/shop/willow/collection-import/status').json()['state']=='pending'
  assert client.get('/shop/rose/collection-import/status',follow_redirects=False).status_code==303
 with store.transaction() as db:
  db.execute("INSERT INTO users(id,shop_id,email,name,role,password,created) VALUES(?,?,?,?,'staff',?,?)",(store.uid(),u['shop_id'],'stylist@example.com','Stylist',store.password_hash(P),store.now()))
 with TestClient(main.app,base_url='https://testserver') as client:
  login(client,'stylist@example.com')
  assert client.get('/shop/willow/collection-import/status').status_code==403

def test_preview_polling_preserves_unsaved_setup_details():
 import shutil,subprocess
 from pathlib import Path
 import pytest
 if not shutil.which('node'):pytest.skip('Node checks the browser status script')
 script=Path(__file__).resolve().parents[1]/'app/static/collection-status.js'
 check=r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const source=fs.readFileSync(process.argv[1],'utf8');
async function scenario(auto,has,dirty,redirected=false){
 let reloads=0;const timers=[],events={},parts={};
 const panel={dataset:{statusUrl:'/shop/willow/collection-import/status',autoPreview:auto,hasPreview:has,state:'pending'},querySelector:q=>parts[q]||(parts[q]={textContent:''})};
 const form={addEventListener:(name,fn)=>events[name]=fn};
 const context={document:{hidden:false,querySelectorAll:q=>q==='form'?[form]:[panel]},setTimeout:fn=>timers.push(fn),location:{reload:()=>reloads++},fetch:async()=>({ok:true,redirected,json:async()=>({state:'ready',message:'Your preview is ready'})})};
 vm.runInNewContext(source,context);
 if(dirty)events.input();
 await timers.shift()();
 return {reloads,parts};
}
(async()=>{
 assert.equal((await scenario('1','0',false)).reloads,1);
 assert.equal((await scenario('1','0',true)).reloads,0,'Typed changes must never be discarded');
 assert.equal((await scenario('0','0',false)).reloads,0,'Other setup steps must never refresh');
 assert.equal((await scenario('1','1',false)).reloads,0,'An existing editable preview must not refresh');
 assert.equal((await scenario('1','0',false,true)).reloads,0,'An expired sign-in must not refresh');
})().catch(error=>{console.error(error);process.exit(1);});
'''
 result=subprocess.run(['node','-e',check,str(script)],capture_output=True,text=True)
 assert result.returncode==0,result.stderr
