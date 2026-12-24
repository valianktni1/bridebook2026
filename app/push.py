"""Web Push delivery. Only opaque inbox IDs and counts leave the app."""
import base64
import json
import logging
import re
import time
from datetime import datetime
from urllib.parse import urlsplit

import requests
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from py_vapid import Vapid
from pywebpush import WebPushException, webpush

from . import store, alerts
from .booking import TZ

log=logging.getLogger(__name__)

def signing_key(c):
    saved=store.settings(c,'pwa-vapid')
    if saved:
        return Vapid.from_pem(store.cipher().decrypt(saved.encode()))
    key=Vapid()
    key.generate_keys()
    store.put(c,'pwa-vapid',store.cipher().encrypt(key.private_pem()).decode())
    return key

def public(c):
    raw=signing_key(c).public_key.public_bytes(serialization.Encoding.X962,serialization.PublicFormat.UncompressedPoint)
    return base64.urlsafe_b64encode(raw).decode().rstrip('=')

def validate(raw):
    try:
        if not isinstance(raw,str) or len(raw)>5000:
            raise ValueError
        data=json.loads(raw)
        endpoint=data['endpoint']
        if not re.fullmatch(r'https://[a-z0-9.-]+/[^\s#\\]{1,3500}',endpoint):
            raise ValueError
        host=urlsplit(endpoint).netloc
        if host not in ('fcm.googleapis.com','push.services.mozilla.com','updates.push.services.mozilla.com',
                        'web.push.apple.com','push.apple.com','notify.windows.com') and not host.endswith(
                            ('.push.apple.com','.notify.windows.com','.push.services.mozilla.com')):
            raise ValueError
        keys={}
        for name,size in [('auth',16),('p256dh',65)]:
            value=data['keys'][name]
            if not re.fullmatch('[A-Za-z0-9_-]+={0,2}',value):
                raise ValueError
            decoded=base64.urlsafe_b64decode(value+'===')
            if len(decoded)!=size:
                raise ValueError
            if name=='p256dh':
                ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(),decoded)
            keys[name]=value
        return dict(endpoint=endpoint,keys=keys)
    except (TypeError,ValueError,KeyError,AttributeError):
        raise ValueError('This push subscription is invalid or the browser is unsupported.') from None

class Direct(requests.Session):
    def post(self,*args,**kwargs):
        kwargs['allow_redirects']=False
        return super().post(*args,**kwargs)

def send(key,subscription,data):
    with Direct() as client:
        try:
            response=webpush(subscription_info=subscription,data=json.dumps(data),
                vapid_private_key=key,vapid_claims={'sub':'mailto:'+store.ADMIN},
                requests_session=client,timeout=6,ttl=300)
            return response.status_code
        except WebPushException as error:
            return error.response.status_code if error.response is not None else 503
        except requests.RequestException:
            return 503

def eligible(c,row,stamp):
    u=c.execute("""SELECT u.*,s.slug FROM sessions x JOIN users u ON u.id=x.user_id
        JOIN shops s ON u.shop_id=s.id WHERE x.token=? AND x.expires>? AND u.id=?
        AND u.active=1 AND u.role IN ('owner','staff')""",(row['session'],stamp,row['person'])).fetchone()
    if not u or not alerts.enabled(c,u['shop_id']):
        return False
    if row['topic']=='trial':
        from .trial_reminders import DUE,WINDOW
        if not c.execute(f'''SELECT 1 FROM ({DUE}) q JOIN trial_reminders r
          ON q.shop_id=r.shop AND q.expires=r.deadline AND q.owner=r.owner
          WHERE r.notice=? AND r.owner=? AND r.channel IN ('waiting','push')''',
          (stamp,stamp+WINDOW,row['notice'],row['person'])).fetchone():
            return False
    pref=alerts.options(c,u)
    if row['topic']!='test':
        if (row['topic'] not in alerts.topics(u) or row['topic'] not in pref['topics']
            or alerts.quiet(pref,datetime.fromtimestamp(stamp,TZ))):
            return False
        if pref['mine'] and row['kind'] in ('visit','fee') and not c.execute(
            'SELECT 1 FROM appointments WHERE id=? AND shop_id=? AND staff_id=?',
            (row['ref'],u['shop_id'],u['id'])).fetchone():
            return False
    return True

def deliver():
    stamp=store.now()
    with store.transaction() as c:
        row=c.execute("""SELECT j.*,d.encrypted,d.session,d.person,i.created,i.topic,i.kind,i.ref,i.seen
            FROM pwa_delivery j JOIN pwa_devices d ON d.endpoint=j.endpoint
            JOIN pwa_inbox i ON i.id=j.notice AND i.person=d.person
            WHERE j.due<=? ORDER BY j.due LIMIT 1""",(stamp,)).fetchone()
        if not row:
            return False
        job=(row['notice'],row['endpoint'])
        if row['seen'] or stamp-row['created']>1800 or not eligible(c,row,stamp):
            c.execute('DELETE FROM pwa_delivery WHERE notice=? AND endpoint=?',job)
            return True
        c.execute('UPDATE pwa_delivery SET due=?,attempts=attempts+1 WHERE notice=? AND endpoint=?',
                  (stamp+60,*job))
        key=signing_key(c)
        data=dict(id=row['notice'],count=alerts.unread(c,row['person']),test=row['topic']=='test')
        if row['topic']=='trial':
            data.update(trialEnd=int(row['ref']))
        if row['topic']=='lead':
            data.update(enquiry=True)
    # Never hold the booking database lock across a network call.
    try:
        sub=validate(store.cipher().decrypt(row['encrypted'].encode()).decode())
        status=send(key,sub,data)
    except Exception as error:
        log.warning('Push dispatch failed (%s)',type(error).__name__)
        status=503
    with store.transaction() as c:
        if row['topic']=='trial' and 200<=status<300:
            c.execute("UPDATE trial_reminders SET channel='push' WHERE notice=? AND channel='waiting'",(row['notice'],))
        if status in (404,410):
            c.execute('DELETE FROM pwa_devices WHERE endpoint=? AND session=?',(row['endpoint'],row['session']))
        elif (status in (408,429) or status>=500) and row['attempts']<3:
            c.execute('UPDATE pwa_delivery SET due=? WHERE notice=? AND endpoint=?',
                      (stamp+30*3**row['attempts'],*job))
        else:
            c.execute('DELETE FROM pwa_delivery WHERE notice=? AND endpoint=?',job)
        if status>=300:
            log.warning('Push service returned HTTP %d',status)
    return True

def run(stop):
    check=0
    while not stop.is_set():
        try:
            stamp=store.now()
            with store.connect() as c:
                pending=c.execute('SELECT 1 FROM pwa_events LIMIT 1').fetchone()
            if pending or stamp>=check:
                with store.transaction() as c:
                    alerts.drain(c,stamp)
                    if stamp>=check:
                        alerts.schedule(c,stamp)
                        check=stamp+60
            start=time.monotonic()
            while not stop.is_set() and time.monotonic()-start<4 and deliver():
                pass
        except Exception as error:
            log.error('Notification worker retry (%s)',type(error).__name__)
        stop.wait(3)
