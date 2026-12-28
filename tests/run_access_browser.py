"""End-to-end recovery in a disposable boutique. No outside accounts or mail."""
import os
import re
import secrets
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from playwright.sync_api import sync_playwright

root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root))
base='http://127.0.0.1:18792'

with tempfile.TemporaryDirectory(prefix='ivory-access-') as folder:
    os.environ.update(DATA_DIR=folder, PUBLIC_URL=base, COOKIE_SECURE='false',
                      ALLOWED_HOSTS='127.0.0.1', MAIL_WORKER='false',
                      BACKUP_WORKER='false', PUSH_WORKER='false')
    from app import store
    assert store.DATA==Path(folder)
    store.init()
    sid=store.uid()
    address='owner@example.org'
    with store.transaction() as db:
        db.execute("INSERT INTO shops(id,name,slug,email,hours,created) VALUES (?,'Willow Bridal','willow',?,'{}',?)",
                   (sid,address,store.now()))
        db.execute("INSERT INTO users(id,shop_id,name,email,role,created) VALUES (?,?,'Louise',?,'owner',?)",
                   (store.uid(),sid,address,store.now()))
    server=subprocess.Popen([sys.executable,'-m','uvicorn','app.main:app','--host','127.0.0.1',
                             '--port','18792','--log-level','error','--no-access-log'],cwd=root)
    try:
        for attempt in range(100):
            try:
                urllib.request.urlopen(base+'/health',timeout=1).close()
                break
            except OSError:
                time.sleep(.1)
        else:
            raise RuntimeError('Local test app did not start')
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.getenv('CHROMIUM_PATH') or pw.chromium.executable_path,
                                       args=['--no-sandbox','--disable-dev-shm-usage'])
            for width in (360,1280):
                page=browser.new_page(viewport={'width':width,'height':800},locale='en-GB')
                page.set_default_timeout(5000)
                errors=[]
                page.on('pageerror',lambda err:errors.append(str(err)))
                def check(name):
                    assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth'),name
                    if os.getenv('SCREENSHOT_DIR'):
                        out=Path(os.environ['SCREENSHOT_DIR'])
                        out.mkdir(exist_ok=True,parents=True)
                        page.screenshot(path=out/f'recovery-{name}-{width}.png',full_page=True)
                def request_link():
                    page.goto(base+'/shop/willow')
                    page.get_by_role('link',name='Forgot your password?').click()
                    page.locator('[name=email]').fill(address)
                    page.get_by_role('button',name='Send password link').click()
                    page.get_by_role('heading',name='Check your email').wait_for()
                    check('requested')
                    with store.connect() as db:
                        body=db.execute("SELECT body FROM outbox WHERE status='queued' AND recipient=?",(address,)).fetchone()[0]
                    return base+re.search(r'/activate\?token=\S+',body)[0]
                old=request_link()
                new=request_link()
                assert page.goto(old).status==400
                assert not page.locator('input[type=password]').count()
                check('older')
                assert page.goto(new).status==200
                check('choose')
                password=secrets.token_urlsafe(20)
                page.locator('[name=password]').fill(password)
                page.locator('[name=confirm]').fill(password+'x')
                page.get_by_role('button',name='Show passwords').click()
                assert page.locator('[name=password]').get_attribute('type')=='text'
                page.get_by_role('button',name='Hide passwords').click()
                assert page.locator('[name=confirm]').get_attribute('type')=='password'
                assert not page.locator('form').evaluate('f=>f.checkValidity()')
                page.locator('[name=confirm]').fill(password)
                page.get_by_role('button',name='Save my password').click()
                page.get_by_role('heading',name='Password saved').wait_for()
                check('saved')
                page.reload()
                assert not page.get_by_role('heading',name='Password saved').count()
                page.locator('[name=email]').fill(address)
                page.locator('[name=password]').fill('not the password')
                page.get_by_role('button',name='Sign in',exact=True).click()
                page.get_by_role('alert').wait_for()
                check('retry')
                page.locator('[name=email]').fill(address)
                page.locator('[name=password]').fill(password)
                page.get_by_role('button',name='Show password').click()
                page.get_by_role('button',name='Sign in',exact=True).click()
                page.wait_for_url('**/shop/willow/onboarding')
                assert not errors,errors
                page.close()
                print('PASS password recovery and owner sign-in',width)
            browser.close()
    finally:
        server.terminate()
        server.wait(timeout=20)
