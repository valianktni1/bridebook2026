"""Shop-scoped installation, preferences and per-device controls."""
import json
import re
from urllib.parse import urlencode
from fastapi import APIRouter, Request, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from . import main, store, alerts, push

router=APIRouter(prefix='/shop/{slug}')

def account(c,request):
    u=request.state.user
    if not (u and u['role'] in ('owner','staff') and request.state.shop_portal
            and u['shop_id']==request.state.portal_shop['id'] and alerts.enabled(c,u['shop_id'])):
        raise HTTPException(403,'Notifications are unavailable for this account.')
    return u

def root(request):
    return '/shop/'+request.state.portal_shop['slug']

@router.get('/app.webmanifest')
def manifest(request:Request):
    shop=request.state.portal_shop
    with store.connect() as c:
        if not alerts.enabled(c,shop['id']):
            raise HTTPException(404)
    path=root(request)
    return JSONResponse(dict(id=path,name=shop['name']+' · Ivory Bridal',short_name='Ivory Bridal',
        start_url=path,scope=path,display='standalone',background_color='#fffaf8',theme_color='#563b50',
        icons=[dict(src=f'/static/ivory-{size}.png',sizes=f'{size}x{size}',type='image/png',
                    purpose='maskable' if size==512 and mask else 'any')
               for size,mask in [(192,False),(512,False),(512,True)]]),
        media_type='application/manifest+json')

@router.get('/worker.js')
def worker(request:Request):
    with store.connect() as c:
        if not alerts.enabled(c,request.state.portal_shop['id']):
            raise HTTPException(404)
    return FileResponse(main.ROOT/'static'/'ivory-worker.js',media_type='text/javascript',
                        headers={'Service-Worker-Allowed':root(request)})

def destination(c,path,u,row):
    kind,ref=row['kind'],row['ref']
    if kind=='trial' and u['role']=='owner':
        return path+'/trial'
    if row['topic'] in alerts.FINANCE:
        from .payments import access
        if access(c,u['shop_id'])[0]:
            return path+'/payments?'+urlencode({'item':ref})+'#pay-'+ref
    if kind in ('visit','fee'):
        return path+'?'+urlencode(dict(tab='diary',visit=ref))
    if kind in ('bride','order'):
        return path+'?'+urlencode(dict(tab='brides',bride=ref))
    if kind=='day':
        return path+'?'+urlencode(dict(tab='diary',date=ref))
    if kind=='wait':
        return path+'?tab=waitlist#wait-'+ref
    return path+'/notifications'

@router.get('/notifications')
def centre(request:Request):
    with store.transaction() as c:
        u=account(c,request)
        prefs=alerts.options(c,u,True)
        topics=alerts.topics(u)
        notices=[]
        for row in c.execute('SELECT * FROM pwa_inbox WHERE person=? ORDER BY created DESC,rowid DESC LIMIT 100',(u['id'],)):
            if row['topic'] not in topics and row['topic']!='test':
                continue
            title=topics[row['topic']][1] if row['topic']!='test' else 'Test notification'
            detail=row['detail'] if row['kind'] in ('day','test','trial') else alerts.describe(c,dict(row,shop=u['shop_id']))[0]
            notices.append(dict(row,title=title,detail=detail))
        public=push.public(c)
        connected=bool(c.execute('SELECT 1 FROM pwa_devices WHERE session=? AND person=?',
                      (request.state.session['token'],u['id'])).fetchone())
    return main.render(request,'notifications.html',shop=request.state.portal_shop,tab='notifications',
        topics=topics,prefs=prefs,notices=notices,public_key=public,connected=connected,
        notice='Preferences saved.' if request.query_params.get('saved') else '')

@router.get('/notifications/{ident}')
def open_notice(request:Request,ident:str):
    with store.transaction() as c:
        u=account(c,request)
        row=c.execute('SELECT * FROM pwa_inbox WHERE person=? AND id=?',(u['id'],ident)).fetchone()
        if not row or row['topic'] not in (*alerts.topics(u),'test'):
            return main.redirect(root(request)+'/notifications')
        c.execute('UPDATE pwa_inbox SET seen=1 WHERE id=?',(ident,))
        return main.redirect(destination(c,root(request),u,row))

@router.post('/notifications')
async def edit(request:Request):
    d=await main.form(request)
    action=d.get('action')
    path=root(request)+'/notifications'
    with store.transaction() as c:
        u=account(c,request)
        person=u['id']
        session=request.state.session['token']
        if action=='save':
            for key in ('start','end'):
                if not re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d',d.get(key,'')):
                    raise ValueError('Choose valid quiet hours.')
            if 'quiet' in d and d['start']==d['end']:
                raise ValueError('Choose different start and end times.')
            prefs=dict(trial_choice=True,topics=[key for key in alerts.topics(u) if key in d],mine='mine' in d,
                       quiet='quiet' in d,start=d['start'],end=d['end'])
            alerts.save(c,u,prefs)
            return main.redirect(path+'?saved=1')
        if action=='read':
            c.execute('UPDATE pwa_inbox SET seen=1 WHERE person=?',(person,))
            return main.redirect(path+'#recent')
        if action=='disable':
            c.execute('DELETE FROM pwa_devices WHERE session=? AND person=?',(session,person))
            return {'ok':True}
        if action=='installed':
            c.execute('INSERT OR IGNORE INTO trial_installs SELECT endpoint FROM pwa_devices WHERE session=? AND person=?',(session,person))
            return {'ok':True}
        if action=='enable':
            sub=push.validate(d.get('subscription'))
            endpoint=store.digest(sub['endpoint'])
            if store.limited(c,'pwa-new:'+person,30,3600):
                raise HTTPException(429,'Please wait before reconnecting this device.')
            alerts.options(c,u,True)
            c.execute('DELETE FROM pwa_devices WHERE session=? OR endpoint=?',(session,endpoint))
            c.execute('INSERT INTO pwa_devices VALUES(?,?,?,?,?)',
                (endpoint,person,session,store.cipher().encrypt(json.dumps(sub).encode()).decode(),store.now()))
            if d.get('installed')=='1':
                c.execute('INSERT OR IGNORE INTO trial_installs VALUES(?)',(endpoint,))
            return {'ok':True}
        if action=='test':
            device=c.execute('SELECT endpoint FROM pwa_devices WHERE person=? AND session=?',(person,session)).fetchone()
            if not device:
                raise ValueError('Enable notifications on this device first.')
            if store.limited(c,'pwa-test:'+person,5,300):
                raise HTTPException(429,'Please wait a few minutes before testing again.')
            ident=store.uid()
            c.execute("""INSERT INTO pwa_inbox VALUES(?,?,'test','test','','Test requested on this device',?,0)""",
                      (ident,person,store.now()))
            c.execute('INSERT INTO pwa_delivery VALUES(?,?,0,?)',(ident,device[0],store.now()))
            return {'ok':True}
        raise ValueError('Choose a notification action.')
