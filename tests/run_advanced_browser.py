"""Grant and revoke access in a disposable boutique using separate browser contexts."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from playwright.sync_api import sync_playwright

root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root))
base='http://127.0.0.1:18793'

with tempfile.TemporaryDirectory(prefix='ivory-advanced-') as folder:
    os.environ.update(DATA_DIR=folder,PUBLIC_URL=base,COOKIE_SECURE='false',ALLOWED_HOSTS='127.0.0.1',
                      MAIL_WORKER='false',BACKUP_WORKER='false',PUSH_WORKER='false')
    from test_service import TestClient,main,store,send,login,P
    from test_trials import activate
    assert store.DATA==Path(folder)
    with TestClient(main.app,base_url=base) as c:
        token=(Path(folder)/'bootstrap-token.txt').read_text()
        assert send(c,'/setup',dict(setup_key=token,password=P,confirm=P)).status_code==303
        assert login(c,store.ADMIN).status_code==303
        shop=activate(c)
        path=base+'/shop/'+shop['slug']
        assert send(c,path+'/advanced',dict(name=shop['name'],email=shop['email'],interest='yes'),path+'?tab=overview').status_code==303
        cookies={cookie.name:cookie.value for cookie in c.cookies.jar}
    server=subprocess.Popen([sys.executable,'-m','uvicorn','app.main:app','--host','127.0.0.1',
                             '--port','18793','--log-level','error','--no-access-log'],cwd=root)
    try:
        for _ in range(100):
            try:
                urllib.request.urlopen(base+'/health',timeout=1).close()
                break
            except OSError:
                if server.poll() is not None:
                    raise RuntimeError('Test server exited')
                time.sleep(.1)
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.environ.get('CHROMIUM_PATH'),args=['--no-sandbox'])
            errors=[]
            for width in (390,1280):
                def page(name):
                    p=browser.new_page(viewport={'width':width,'height':880})
                    p.set_default_timeout(5000)
                    p.context.add_cookies([dict(name=name,value=cookies[name],url=base)])
                    p.on('pageerror',lambda exc:errors.append(str(exc)))
                    return p
                admin=page('bb_session')
                owner=page(main.shop_cookie(shop))
                admin.goto(base+'/admin/advanced')
                admin.get_by_role('button',name='Enable free Advanced trial').click()
                admin.get_by_text('Free Advanced until',exact=False).first.wait_for()
                owner.goto(path+'/onboarding')
                owner.get_by_role('link',name='Explore stock',exact=True).click()
                owner.get_by_text('Start with one item',exact=True).first.wait_for()
                owner.goto(path+'?tab=overview')
                owner.locator('.iv-start').get_by_text('Add a stock item').click()
                owner.locator('[data-item-form]').wait_for()
                owner.goto(path+'?tab=overview')
                owner.locator('.iv-start').get_by_text('Payment setup',exact=False).click()
                owner.locator('.guide').wait_for()
                admin.get_by_text('Manage free access').click()
                admin.locator('form[action="/admin/advanced/trial"] [name=confirm]').check()
                admin.get_by_role('button',name='End free Advanced access').click()
                admin.get_by_role('button',name='Enable free Advanced trial').wait_for()
                assert owner.goto(path+'/inventory').status==403
                assert not errors,errors
                for p in (owner,admin):
                    p.context.close()
                print('PASS free trial, stock, payment setup, revocation at',width)
            browser.close()
    finally:
        server.terminate()
        server.wait(timeout=20)
