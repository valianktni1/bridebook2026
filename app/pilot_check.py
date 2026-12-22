"""Offline release rehearsal against a disposable copy from a read-only backup."""
import os
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path
from types import SimpleNamespace

def check(archive):
    if 'app.store' in sys.modules:
        raise RuntimeError('Use a new process for the rehearsal.')
    with tempfile.TemporaryDirectory(prefix='ivory-pilot-') as tmp:
        os.environ.update(DATA_DIR=tmp,MAIL_WORKER='false',BACKUP_WORKER='false',PUSH_WORKER='false')
        with zipfile.ZipFile(archive) as backup:
            for name in ('bridebook.sqlite3','secret.key'):
                with backup.open(name) as src, (Path(tmp)/name).open('xb') as dest:
                    shutil.copyfileobj(src,dest)
        from . import main, store, alerts, pwa, push
        if store.DATA!=Path(tmp).resolve():
            raise RuntimeError('Expected isolated data directory.')
        store.init()
        with store.transaction() as c:
            alerts.configure(c,'pilot')
            shop=dict(c.execute("SELECT * FROM shops WHERE slug='marks-boutique'").fetchone())
            if not alerts.enabled(c,shop['id']):
                raise ValueError('Marks Boutique is paused or the trial has ended.')
            if c.execute("SELECT 1 FROM pwa_gate WHERE scope!=?",(shop['id'],)).fetchone():
                raise ValueError('Pilot is not isolated.')
            user=c.execute("SELECT * FROM users WHERE shop_id=? AND active=1 AND role='owner' LIMIT 1",
                           (shop['id'],)).fetchone()
            if not user:
                raise ValueError('No active Marks Boutique owner found.')
            c.execute('DELETE FROM pwa_delivery')
            c.execute('DELETE FROM pwa_devices')
            c.execute('DELETE FROM pwa_events')
            c.execute('DELETE FROM pwa_inbox')
            prefs=alerts.options(c,user,True)
            prefs.update(topics=list(alerts.TOPICS),quiet=False,mine=False)
            alerts.save(c,user,prefs)
            # No real bride or business event is changed.
            bid=store.uid()
            c.execute("""INSERT INTO users(id,shop_id,email,name,role,created)
                    VALUES(?,?,?,'Private preflight','bride',?)""",
                      (bid,shop['id'],bid+'@example.invalid',store.now()))
            alerts.drain(c,store.now())
            if alerts.unread(c,user['id'])!=1:
                raise RuntimeError('Pilot inbox failed.')
            key=push.public(c)
        request=SimpleNamespace(state=SimpleNamespace(user=dict(user),portal_shop=shop,
            shop_portal=True,session={'token':'test','csrf':'test'}),query_params={},
            url=SimpleNamespace(path='/shop/marks-boutique/notifications'))
        with store.connect() as c:
            if key!=push.public(c):
                raise RuntimeError('Notification signing key could not be reloaded.')
        if b'Private preflight' not in pwa.centre(request).body or b'standalone' not in pwa.manifest(request).body:
            raise RuntimeError('Pilot notification page or manifest failed.')
        for name in ['ivory-worker.js','ivory-app.js','ivory-app.css','ivory-192.png','ivory-512.png']:
            if not (main.ROOT/'static'/name).is_file():
                raise RuntimeError('Missing PWA asset.')
        print('Marks Boutique offline rehearsal passed. No messages were sent.')

if __name__=='__main__':
    check(sys.argv[1])
