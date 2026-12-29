"""Generate disposable Storybook views from the same templates used by FastAPI."""
from pathlib import Path
import os
import re
import sys
import tempfile

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
sys.path.insert(0, str(root/'tests'))
dest = root/'stories'/'generated'
dest.mkdir(exist_ok=True)

with tempfile.TemporaryDirectory(prefix='ivory-stories-') as folder:
    os.environ.update(DATA_DIR=folder, MAIL_WORKER='false', BACKUP_WORKER='false',
                      PUBLIC_URL='https://testserver', ALLOWED_HOSTS='testserver')
    from test_service import main, store, send, login, P, TestClient, free_day, make_booking, set_password
    assert store.DATA == Path(folder)
    with TestClient(main.app, base_url='https://testserver') as c:
        key=(Path(folder)/'bootstrap-token.txt').read_text()
        assert send(c, '/setup', dict(setup_key=key,password=P,confirm=P)).status_code==303
        assert login(c,store.ADMIN).status_code==303
        assert send(c,'/admin/shop',dict(name='Willow Bridal Studio',slug='willow',
                    owner_name='Emma',email='store@example.invalid',owner_email='emma@example.invalid'),
                    '/admin?tab=shops').status_code==303
        studio='/admin/shops/willow'
        def render(name,url,expected=200):
            r=c.get(url)
            assert r.status_code==expected, name
            html=re.sub(r'(<input[^>]*name="(?:csrf|token)"[^>]*value=")[^"]*"', r'\1"',r.text)
            html=re.sub(r'<script\b[^>]*>.*?</script>', '', html, flags=re.S)
            html=re.sub(r'<link rel="manifest"[^>]*>', '', html)
            (dest/(name+'.html')).write_text(html,encoding='utf-8')
        render('trial','/signup')
        render('setup',studio+'/onboarding')
        def setup_state(value):
            with store.transaction() as db:
                sid=db.execute("SELECT id FROM shops WHERE slug='willow'").fetchone()[0]
                store.put(db,'onboarding:'+sid,value)
        setup_state(dict(done=['details'],suggested={'1':{'open':True,'from':'10:00','to':'17:00'}}))
        render('setup-hours',studio+'/onboarding?stage=hours')
        setup_state(dict(done=['details','visits']))
        render('setup-share',studio+'/onboarding?stage=share')
        setup_state({})
        render('empty',studio+'?tab=overview')
        day=free_day()
        for name in ('Olivia','Isla','Charlotte'):
            ident=make_booking(suffix=name.lower())
            with store.transaction() as db:
                row=db.execute('SELECT * FROM appointments WHERE id=?',(ident,)).fetchone()
                db.execute("UPDATE users SET name=? WHERE id=?",(name,row['bride_id']))
                db.execute("UPDATE appointments SET status=? WHERE id=?",('requested' if name=='Isla' else 'confirmed',ident))
        render('day',studio+'?tab=overview&date='+day)
        render('week',studio+'?tab=diary&view=week&date='+day)
        render('brides',studio+'?tab=brides')
        render('booking','/book/willow?date='+day)
        set_password(row['bride_id'])
        c.cookies.clear()
        assert login(c,'charlotte@example.com').status_code==303
        render('portal','/bride')

        # Private, disposable trial accounts. Rendering never contacts Stripe.
        from test_trials import activate
        c.cookies.clear()
        shop=activate(c,'studio@example.org')
        path='/shop/'+shop['slug']
        render('signup-welcome',path+'/onboarding')
        render('install',path+'/onboarding')
        render('install-settings',path+'?tab=settings')
        with store.transaction() as db:
            db.execute('UPDATE boutique_trials SET expires=? WHERE shop_id=?',(store.now()+259200,shop['id']))
        os.environ.update(IVORY_BOUTIQUE_KEY='rk_test_fixture',IVORY_BOUTIQUE_PRICE='price_fixture',IVORY_BOUTIQUE_TAX='off')
        render('trial-reminder',path+'/onboarding')
        render('trial-review',path+'/trial')
        os.environ.pop('IVORY_BOUTIQUE_KEY')
        render('trial-help',path+'/trial')
        from app import advanced_access
        assert send(c,path+'/advanced',dict(name=shop['name'],email=shop['email'],interest='yes'),path+'?tab=overview').status_code==303
        with TestClient(main.app,base_url='https://testserver') as platform:
            assert login(platform,store.ADMIN).status_code==303
            owner_client,c=c,platform
            render('advanced-grant','/admin/advanced')
            c=owner_client
        advanced_access.grant_requested(shop['slug'],shop['email'])
        with store.transaction() as db:
            db.execute('UPDATE boutique_trials SET expires=? WHERE shop_id=?',(store.now()+25*86400,shop['id']))
        render('advanced-start',path+'?tab=overview')
        render('advanced-setup',path+'/onboarding')
        render('advanced-inventory',path+'/inventory')
        render('advanced-payments',path+'/guide/payments')

        # Fictional local records for the platform dashboard. No keys, customers or network calls.
        c.cookies.clear()
        assert login(c,store.ADMIN).status_code==303
        os.environ['IVORY_BOUTIQUE_KEY']='rk_test_fixture'
        with store.transaction() as db:
            now=store.now()
            store.put(db,'smtp',{'enabled':True})
            db.execute("UPDATE shops SET name='Wren & Rose',email='hello@wren.example' WHERE id=?",(shop['id'],))
            db.execute("UPDATE boutique_trials SET started=?,expires=? WHERE shop_id=?",(now-28*86400,now+2*86400,shop['id']))
            for i,(slug,name,days,phase) in enumerate([
               ('clover','Clover Bridal',-3,''),('fern','Fern & Pearl',-25,'paid'),
               ('lunar','Luna Atelier',2,'scheduled'),('maison','Maison Elodie',-28,'attention'),
               ('opal','Opal Brides',20,''),('sample','Sample Boutique',-16,'')]):
                sid=store.uid()
                start=now+(days-30)*86400
                end=now+days*86400
                db.execute("INSERT INTO shops(id,name,slug,email,hours,created) VALUES(?,?,?,?,?,?)",
                           (sid,name,slug,'hello@'+slug+'.example','{}',start))
                db.execute("INSERT INTO boutique_trials(shop_id,email,started,expires,state,updated) VALUES(?,?,?,?,?,?)",
                           (sid,'hello@'+slug+'.example',start,end,'active' if phase in ('paid','attention') else 'trial',start))
                done=['details','visits'][:(2 if phase else i%3)]
                store.put(db,'onboarding:'+sid,dict(done=done,complete=bool(phase)))
                if phase:
                    db.execute("INSERT INTO boutique_checkout(shop,ref,price,phase,paid_until,live,subscription,deadline,created) VALUES(?,?,?,?,?,1,?,?,?)",
                               (sid,store.uid(),'price_fixture',phase,now+5*86400 if phase=='paid' else 0,
                                'sub_Story'+slug,end,start))
                if slug=='sample':
                    db.execute("INSERT INTO admin_bin VALUES(?,1,?,?)",(sid,now,'story'))
                    db.execute("UPDATE shops SET active=0 WHERE id=?",(sid,))
        with store.transaction() as db:
            store.put(db,'onboarding:'+shop['id'],dict(done=['details','visits']))
        render('boutique-account','/admin/boutiques/'+shop['slug'])
        render('boutique-manual','/admin/boutiques/willow')
        render('advanced-active','/admin/advanced')
        render('admin-overview','/admin')
        render('admin-trials','/admin?tab=trials')
        render('admin-bin','/admin?tab=bin')
        render('admin-shops','/admin?tab=shops')
        for tab in ('accounts','appointments','email','invoices','system','activity'):
            render('admin-'+tab,'/admin?tab='+tab)

        render('access-login','/shop/willow')
        render('access-request','/shop/willow/forgot')
        render('access-replaced','/activate',400)
        with store.transaction() as db:
            user=db.execute("SELECT * FROM users WHERE email='emma@example.invalid'").fetchone()
            token=store.invite(db,user).split('token=')[1]
        uri='/activate?token='+token
        render('access-change',uri)
        assert token not in (dest/'access-change.html').read_text()
        result=send(c,'/activate',dict(token=token,password=P,confirm=P),uri)
        assert result.status_code==303
        render('access-saved',result.headers['location'])
        assert 'Password saved' in (dest/'access-saved.html').read_text()
        render('access-help','/admin?tab=accounts')
