"""Render current server templates for isolated browser checks without a live NAS.
Produces a temporary JSON bundle; do not commit generated snapshots or credentials.
"""
import gzip,json,os,tempfile,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
os.environ.update(MAIL_WORKER='false',BACKUP_WORKER='false',COOKIE_SECURE='false',PUBLIC_URL='https://ivory-qa.test',ALLOWED_HOSTS='ivory-qa.test,testserver')
with tempfile.TemporaryDirectory(prefix='ivory-launch-dom-') as folder:
 os.environ['DATA_DIR']=folder
 from fastapi.testclient import TestClient
 from app import main,store
 with TestClient(main.app,base_url='https://ivory-qa.test') as client:
  import re
  def token(page):return re.search(r'name="csrf" value="([^"]+)"',page.text).group(1)
  setup=client.get('/setup')
  client.post('/setup',data={'csrf':token(setup),'setup_key':(Path(folder)/'bootstrap-token.txt').read_text(),'password':'Disposable browser QA 2026!','confirm':'Disposable browser QA 2026!'})
  login=client.get('/admin');client.post('/admin',data={'csrf':token(login),'email':store.ADMIN,'password':'Disposable browser QA 2026!'})
  admin=client.get('/admin')
  client.post('/admin/shop',data={'csrf':token(admin),'name':'Willow Bridal Studio','slug':'willow','email':'willow@example.invalid','owner_name':'Emma Test','owner_email':'owner@example.invalid'})
  with store.transaction() as db:
   shop=dict(db.execute("SELECT * FROM shops WHERE slug='willow'").fetchone())
   db.execute("UPDATE users SET password=? WHERE shop_id=? AND role='owner'",(store.password_hash('Disposable owner QA 2026!'),shop['id']))
   store.put(db,'collection-preview:'+shop['id'],{'id':store.uid(),'created':store.now(),'website':'https://boutique.example/','pages':2,'warnings':[],'designers':['Rose Designer'],'items':[{'id':'qa-gown','name':'Elodie','designer':'Rose Designer','price':'1499.50','description':'A lovely lace gown.','image':'','source':'https://boutique.example/dresses/elodie','confidence':'Website product details'}]})
  root='/admin/shops/willow';paths=[root+'/onboarding?step='+key for key in ['brand','details','visits','team','collection','workflow','website','tour']]+[root+'/readiness',root+'/collection-import?setup=1','/admin/forgot']
  bundle={}
  for path in paths:
   response=client.get(path)
   bundle[path]={'status':200,'type':'text/html','body':response.text,'headers':{'Content-Security-Policy':response.headers['content-security-policy'],'Referrer-Policy':response.headers['referrer-policy']}}
  for p in (main.ROOT/'static').iterdir():
   if p.is_file() and p.name!='fonts.css':bundle['/static/'+p.name]={'status':200,'type':'application/javascript' if p.suffix=='.js' else 'text/css' if p.suffix=='.css' else 'image/svg+xml','body':p.read_text()}
  bundle['/static/fonts.css']={'proxy':'https://bridebook.ivorydigital.uk/static/fonts.css'}
  bundle[root+'/collection-import/status']={'status':200,'type':'application/json','body':json.dumps({'state':'idle','message':''})}
  target=Path('/tmp/ivory-launch-snapshots.gz');target.write_bytes(gzip.compress(json.dumps(bundle).encode()))
  print(json.dumps({'file':str(target),'bytes':target.stat().st_size,'routes':len(bundle)}))
