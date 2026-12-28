"""Exercise the mobile importer with a disposable app and simulated public site.

Requires the Python Playwright package and Chromium. No live boutique or mail
service is touched. Parser, transport and transaction checks live in pytest.
"""
import os,subprocess,sys,tempfile,time,urllib.request
from pathlib import Path
from playwright.sync_api import sync_playwright

root=Path(__file__).resolve().parents[1]
server_code='''
import io
from PIL import Image
from app import main,collection_import as imp
from app.store import uid,now
import uvicorn

def simulated_website(url):
 return {'id':uid(),'created':now(),'website':url,'pages':3,'warnings':[],
 'designers':['Rose Designer'], 'items':[{'id':uid(),'name':'Elodie','designer':'Rose Designer',
 'description':'A lovely lace gown.','price':'1499.50','image':'https://boutique.example/elodie.jpg',
 'source':'https://boutique.example/dresses/elodie','confidence':'Website product details'}]}

def simulated_photo(url,deadline):
 out=io.BytesIO();Image.new('RGB',(800,1000),(213,187,198)).save(out,'JPEG');return out.getvalue()
imp.scan=simulated_website;imp.image_bytes=simulated_photo
uvicorn.run(main.app,host='127.0.0.1',port=18769,log_level='error')
'''
with tempfile.TemporaryDirectory(prefix='ivory-import-ui-') as folder:
 env={**os.environ,'DATA_DIR':folder,'COOKIE_SECURE':'false','MAIL_WORKER':'false','BACKUP_WORKER':'false','PUBLIC_URL':'http://127.0.0.1:18769','ALLOWED_HOSTS':'127.0.0.1,localhost,testserver'}
 server=subprocess.Popen([sys.executable,'-c',server_code],cwd=root,env=env)
 try:
  base=env['PUBLIC_URL']
  for attempt in range(60):
   try:urllib.request.urlopen(base+'/health',timeout=1);break
   except OSError:
    if server.poll() is not None:raise RuntimeError('Test server did not start.')
    time.sleep(.2)
  with sync_playwright() as pw:
   browser=pw.chromium.launch(executable_path=os.environ.get('CHROMIUM_PATH') or pw.chromium.executable_path,headless=True,args=['--no-sandbox','--disable-dev-shm-usage'])
   page=browser.new_page(viewport={'width':414,'height':896});errors=[]
   page.on('pageerror',lambda error:errors.append(str(error)))
   page.goto(base+'/signup')
   page.get_by_label('Your name',exact=True).fill('Emma Test')
   page.get_by_label('Boutique name',exact=True).fill('Rose Boutique')
   page.get_by_label('Your email',exact=True).fill('owner@example.com')
   page.get_by_role('button',name='Continue',exact=True).click()
   page.get_by_label('Create a password',exact=False).fill('A private browser test 2026!')
   page.get_by_label('Repeat your password',exact=True).fill('A private browser test 2026!')
   page.locator('[name=privacy]').check()
   page.get_by_role('button',name='Start my free 30-day trial').click()
   page.wait_for_url('**/onboarding')
   shop_root=page.url.removesuffix('/onboarding')
   welcome=page.get_by_role('dialog',name='Thank you for joining Ivory Bridal!')
   welcome.wait_for()
   assert 'owner@example.com' in welcome.inner_text()
   assert 'spam or junk' in welcome.locator('strong').inner_text()
   welcome.get_by_role('button',name='Continue setup').click()
   welcome.wait_for(state='hidden')
   page.locator('#qs-site').click()
   page.reload()
   assert page.locator('#signup-welcome').count()==0
   page.goto(shop_root+'/onboarding?step=collection')
   page.get_by_role('link',name='Import from my website',exact=True).click()
   page.get_by_label('Your boutique website or collection page').fill('https://boutique.example/')
   page.locator('[name=permission]').check()
   page.get_by_role('button',name='Find my designers & dresses',exact=True).click()
   page.get_by_role('heading',name='Your website preview').wait_for()
   assert page.locator('.trial-banner').count()==0
   assert page.get_by_label('Add this dress').is_checked() is False
   photo=page.locator('[data-import-photo]');photo.scroll_into_view_if_needed()
   page.wait_for_function('document.querySelector("[data-import-photo]").naturalWidth>0')
   assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1')
   page.get_by_label('Dress name',exact=True).fill('Elodie reviewed')
   page.get_by_label('Add this dress').check()
   page.locator('[name=designers]').check()
   page.locator('[name=permission]').last.check()
   page.screenshot(path='/tmp/ivory-import-mobile.png',full_page=True)
   page.get_by_role('button',name='Add selected designers & dresses').click()
   page.wait_for_url('**/onboarding?step=collection&notice=*')
   assert '1 dresses added' in page.locator('.notice').inner_text()
   page.goto(shop_root+'?tab=dresses')
   page.get_by_role('heading',name='Elodie reviewed',exact=True).wait_for()
   assert page.locator('.dress-card img').count()==1
   page.set_viewport_size({'width':1440,'height':1000})
   page.goto(shop_root+'/collection-import?setup=1')
   page.get_by_role('button',name='Find my designers & dresses',exact=True).wait_for()
   assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1')
   assert not errors,errors
   browser.close()
   print('Mobile signup → import preview → edit/select → copied photo → collection verified; desktop layout checked; no browser script errors.')
 finally:
  server.terminate();server.wait(timeout=15)
