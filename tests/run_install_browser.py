"""Isolated signup and app installation checks. No external mail, push or billing."""
import os
import secrets
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from playwright.sync_api import sync_playwright

root = Path(__file__).resolve().parents[1]
base = 'http://127.0.0.1:18781'
with tempfile.TemporaryDirectory(prefix='ivory-install-ui-') as folder:
    env = dict(os.environ, DATA_DIR=folder, PUBLIC_URL=base, MAIL_WORKER='false',
               PUSH_WORKER='false', BACKUP_WORKER='false', COOKIE_SECURE='true')
    server = subprocess.Popen([sys.executable, '-m', 'uvicorn', 'app.main:app',
        '--host', '127.0.0.1', '--port', '18781', '--log-level', 'error'], cwd=root, env=env)
    try:
        for attempt in range(80):
            if server.poll() is not None:
                raise RuntimeError('Test server exited')
            try:
                urllib.request.urlopen(base+'/health', timeout=1).close()
                break
            except OSError:
                time.sleep(.1)
        else:
            raise RuntimeError('Test server not ready')
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.environ.get('CHROMIUM_PATH') or pw.chromium.executable_path,
                        args=['--no-sandbox', '--disable-dev-shm-usage'])
            errors=[]
            def page_for(agent, width=390, height=844, state=None):
                context=browser.new_context(viewport=dict(width=width,height=height), user_agent=agent, storage_state=state)
                page=context.new_page()
                page.set_default_timeout(5500)
                page.on('pageerror',lambda err:errors.append(str(err)))
                return page

            page=page_for('iPhone Safari')
            page.goto(base+'/signup')
            page.get_by_label('Your name',exact=True).fill('Test')
            page.get_by_label('Boutique name',exact=True).fill('Petal Test Boutique')
            page.get_by_label('Your email',exact=True).fill('test@example.org')
            page.get_by_role('button',name='Continue',exact=True).click()
            password=secrets.token_urlsafe(24)
            page.get_by_label('Create a password').fill(password)
            page.get_by_label('Repeat your password').fill(password)
            page.locator('[name=privacy]').check()
            page.get_by_role('button',name='Start my free 30-day trial').click()
            page.wait_for_url('**/onboarding')
            setup=page.url
            shop=setup.removesuffix('/onboarding')
            page.locator('#signup-welcome:modal').wait_for()
            assert not page.locator('[data-install]').is_visible()
            page.get_by_role('button',name='Continue setup').click()
            page.locator('[data-install]').wait_for()
            page.wait_for_function('!!navigator.serviceWorker.controller')
            assert page.evaluate('navigator.serviceWorker.ready.then(r=>r.scope)')==shop
            assert page.locator('link[rel=manifest]').evaluate('link=>link.href')==shop+'/app.webmanifest'
            assert page.locator('#ib-opt-in').count()==0
            cdp=page.context.new_cdp_session(page)
            assert not cdp.send('Page.getAppManifest')['errors']
            assert not cdp.send('Page.getInstallabilityErrors')['installabilityErrors']
            state=page.context.storage_state()
            page.locator('#ib-install').click()
            assert 'Add to Home Screen' in page.locator('#ib-help:modal').inner_text()
            page.get_by_role('button',name='Done').click()
            page.locator('#ib-close').click()
            page.reload()
            assert not page.locator('[data-install]').is_visible()
            assert not page.locator('#signup-welcome').count()
            page.goto(shop+'?tab=settings#ib-settings')
            page.locator('#ib-install').click()
            page.locator('#ib-help:modal').wait_for()
            page.keyboard.press('Escape')
            page.locator('#ib-help').wait_for(state='hidden')
            assert page.locator('#ib-install').evaluate('e=>e===document.activeElement')
            page.goto(setup)
            page.evaluate('Date.now=()=>new Date().getTime()+15*86400000; dispatchEvent(new Event("pageshow"))')
            page.locator('[data-install]').wait_for()
            print('PASS signup welcome, live worker scope, later, settings, keyboard and reminder')
            for agent,label,width,height in [('Android SamsungBrowser','Samsung Internet',320,565),
                    ('Android Chrome','Chrome on Android',412,750),('Instagram iPhone','Open in Safari',375,646),
                    ('FBAV Android','Open in Chrome',600,330),('X11 Chrome','Chrome or Edge',1366,768),
                    ('Macintosh Version/18 Safari','Safari on Mac',1080,720)]:
                p=page_for(agent,width,height,state)
                if agent.startswith('Macintosh'):
                    p.add_init_script("Object.defineProperty(navigator,'platform',{value:'MacIntel'})")
                p.goto(setup+'?stage=boutique')
                p.locator('#ib-install').click()
                modal=p.locator('#ib-help:modal')
                assert label in modal.inner_text()
                assert modal.evaluate('e=>e.scrollWidth<=e.clientWidth+1 && e.getBoundingClientRect().top>=0 && e.getBoundingClientRect().bottom<=innerHeight+1')
                assert p.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
                if label.startswith('Open'):
                    p.evaluate("Object.defineProperty(navigator,'clipboard',{value:{writeText:async v=>window.copied=v}})")
                    p.locator('#ib-copy').click()
                    assert p.evaluate('window.copied')==shop
                p.locator('#ib-done').click()
                if width>=1000:
                    p.locator('#ib-later').click()
                    assert not p.locator('[data-install]').is_visible()
                p.context.close()
                print('PASS guide',label)
            # The browser's OS install prompt cannot be clicked in headless Chromium.
            # Exercise the action and lifecycle with a single-use synthetic event.
            def offer(p,outcome):
                p.evaluate("""outcome=>{
                    const e=new Event('beforeinstallprompt',{cancelable:true});
                    e.prompt=async()=>{window.calls=(window.calls||0)+1};
                    e.userChoice=Promise.resolve({outcome});
                    window.dispatchEvent(e);
                }""",outcome)
            p=page_for('Android Chrome',state=state)
            p.goto(setup)
            offer(p,'dismissed')
            p.locator('#ib-install').click()
            assert p.evaluate('window.calls')==1 and not p.locator('[data-install]').is_visible()
            p.goto(shop+'?tab=settings')
            p.locator('#ib-install').click()
            offer(p,'accepted')
            p.locator('#ib-prompt').click()
            assert p.evaluate('window.calls')==1
            assert p.locator('#ib-installed').is_visible() and not p.locator('#ib-install').is_visible()
            p.goto(setup)
            assert not p.locator('[data-install]').is_visible()
            p=page_for('iPhone',state=state)
            p.add_init_script("Object.defineProperty(navigator,'standalone',{value:true})")
            p.goto(setup)
            assert not p.locator('[data-install]').is_visible()
            p.goto(shop+'?tab=settings')
            assert p.locator('#ib-installed').is_visible() and not p.locator('#ib-install').is_visible()
            p.wait_for_function("!!navigator.serviceWorker.controller")
            p.context.set_offline(True)
            p.goto(shop)
            assert 'Connection lost' in p.locator('body').inner_text()
            assert 'Petal Test' not in p.locator('body').inner_text()
            print('PASS simulated native prompt and standalone mode, actual offline response')
            # Exercise the rendered controls with a separate local admin login.
            admin=page_for('Chrome',1280,820)
            admin.goto(base+'/setup')
            local_password=secrets.token_urlsafe(24)
            admin.locator('[name=setup_key]').fill((Path(folder)/'bootstrap-token.txt').read_text().strip())
            admin.locator('[name=password]').fill(local_password)
            admin.locator('[name=confirm]').fill(local_password)
            admin.locator('form button[type=submit], form button:not([type])').first.click()
            admin.wait_for_url('**/admin?created=1')
            admin.locator('[name=email]').fill('admin@ivorydigital.uk')
            admin.locator('[name=password]').fill(local_password)
            admin.get_by_role('button',name='Sign in',exact=True).click()
            admin.wait_for_url('**/admin')
            admin.goto(base+'/admin?tab=shops')
            admin.locator('details.iv-row > summary').click()
            for action,expected in [('Hide',0),('Show',1)]:
                admin.get_by_role('button',name=action+' install button').click()
                admin.locator('details.iv-row[open]').wait_for()
                page.goto(shop+'?tab=settings')
                assert page.locator('#ib-install').count()==expected
            print('PASS admin hides and restores the install control')
            assert not errors, errors
            browser.close()
    finally:
        server.terminate()
        server.wait(timeout=10)
