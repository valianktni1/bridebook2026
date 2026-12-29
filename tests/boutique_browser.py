"""Run with python tests/boutique_browser.py. All browser traffic stays inside TestClient."""
import os, sys, tempfile
from pathlib import Path
from urllib.parse import urlparse
from playwright.sync_api import sync_playwright

root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root))
with tempfile.TemporaryDirectory() as folder:
    os.environ.update(DATA_DIR=folder,MAIL_WORKER='false',BACKUP_WORKER='false',
                      PUBLIC_URL='https://testserver',ALLOWED_HOSTS='testserver')
    from test_service import TestClient,main,store,send,login,P
    from test_trials import activate
    assert store.DATA==Path(folder)
    with TestClient(main.app,base_url='https://testserver') as c,sync_playwright() as pw:
        key=(Path(folder)/'bootstrap-token.txt').read_text()
        assert send(c,'/setup',dict(setup_key=key,password=P,confirm=P)).status_code==303
        assert login(c,store.ADMIN).status_code==303
        shop=activate(c,'team@example.invalid')
        sid=shop['id']
        with store.transaction() as db:
            store.put(db,'onboarding:'+sid,dict(done=['details','visits']))
            db.execute("UPDATE shops SET name='Wren & Rose Bridal' WHERE id=?",(sid,))
        page_url='/admin/boutiques/'+shop['slug']
        def handle(route):
            r=route.request
            url=urlparse(r.url)
            assert url.hostname=='testserver'
            response=c.request(r.method,r.url,content=r.post_data_buffer,
                headers={'content-type':r.headers.get('content-type','')},follow_redirects=True)
            route.fulfill(status=response.status_code,headers={k:v for k,v in response.headers.items()
                    if k not in ('content-encoding','content-length','set-cookie')},body=response.content)
        browser=pw.chromium.launch(executable_path=os.getenv('CHROME_BIN'),args=['--no-sandbox'])
        p=browser.new_page(viewport={'width':360,'height':820},has_touch=True,is_mobile=True)
        p.set_default_timeout(4000)
        p.route('**/*',handle)
        errors=[]
        p.on('pageerror',lambda e:errors.append(str(e)))
        p.goto('https://testserver/admin?tab=trials')
        p.locator('.ba-open').first.tap()
        p.wait_for_url('**'+page_url)
        assert urlparse(p.url).path==page_url,p.url
        def submit(op):
            form=p.locator('form').filter(has=p.locator('input[name="operation"][value="'+op+'"]'))
            form.locator('input[name=confirm]').check()
            with p.expect_navigation():form.locator('button').tap()
            p.wait_for_selector('.ba')
        p.locator('summary',has_text='Turn on free Advanced').tap()
        submit('grant')
        assert p.locator('.ba-on').inner_text()=='On'
        p.goto("https://testserver"+page_url)
        for w in [320,344,360,390,412,540,680,768,820,980,1024,1280,1440]:
            p.set_viewport_size({'width':w,'height':850})
            p.evaluate('document.fonts.ready')
            for night in [False,True]:
                p.evaluate('on=>{document.body.classList.toggle("evening",on);document.querySelectorAll(".ba details").forEach(d=>d.open=false);window.scrollTo(0,0)}',night)
                if os.getenv('BA_SHOTS') and w in (320,390,768,1280):
                    p.screenshot(path=f'../ba-{w}-{night}.png',animations='disabled',full_page=True)
                p.evaluate('document.querySelectorAll(".ba details").forEach(d=>d.open=true)')
                bad=p.evaluate('''()=>[...document.querySelectorAll('.ba *,body,main')].filter(e=>e.clientWidth&&
                 !e.closest('.ba-flower')&&!e.matches('.ba-cover,svg,input[type="hidden"]')&&
                 (e.scrollWidth>e.clientWidth+3||e.getBoundingClientRect().right>innerWidth+2)).map(e=>[e.tagName,e.className,e.scrollWidth,e.clientWidth])''')
                if bad:errors.append([w,night,bad])
            print(w,'checked',flush=True)
        p.set_viewport_size({'width':344,'height':760})
        p.locator('select[name=extension_days]').select_option('7')
        submit('extend')
        p.locator('summary',has_text='Turn off free Advanced').tap()
        submit('stop')
        assert p.locator('.ba-state').inner_text()=='Off'
        p.goto('https://testserver/admin/shops/'+shop['slug'])
        p.locator('a[href="'+page_url+'"]').first.tap()
        p.wait_for_selector('.ba')
        for tab in ('overview','trials','shops','accounts','appointments','invoices','email','activity','system','bin','advanced'):
            p.goto('https://testserver/admin'+('/advanced' if tab=='advanced' else '?tab='+tab))
            for w in [320,360,412,768,1280]:
                p.set_viewport_size({'width':w,'height':820})
                if p.evaluate('document.documentElement.scrollWidth>innerWidth+1'):
                    errors.append((tab,w,'overflow',p.evaluate('''[...document.querySelectorAll('main *')].filter(e=>e.getBoundingClientRect().right>innerWidth+1).slice(0,5).map(e=>[e.tagName,e.className])''')))
            print('admin',tab,flush=True)
        browser.close()
        assert not errors,errors[:6]
        print('PASS boutique browser')
