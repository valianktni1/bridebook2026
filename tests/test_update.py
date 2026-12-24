"""Check upgrade ordering/fail-closed behavior without a Docker daemon or live data."""
import os,subprocess,sqlite3,zipfile
from pathlib import Path
import pytest
ROOT=Path(__file__).resolve().parents[1]
@pytest.mark.parametrize('mode,success',[('pilot',True),('rehearsal',False),('ok',True),('build',False),('backup',False),('config',False),('dirty',False),('recovery',False),('missing-payment',False),('keep-payment',True)])
def test_upgrade_stops_before_recreate_on_failure(tmp_path,mode,success):
 app=tmp_path/'app';app.mkdir();(app/'compose.yaml').write_text('name: bridebook2026\n')
 data=tmp_path/'clientdata';data.mkdir();(data/'keep').write_text('must stay unchanged')
 bins=tmp_path/'bin';bins.mkdir();log=tmp_path/'commands.log'
 fake='''#!/usr/bin/env python3
import os,sys,pathlib,json
name=pathlib.Path(sys.argv[0]).name;a=sys.argv[1:];mode=os.environ['FAKE_MODE']
with open(os.environ['FAKE_LOG'],'a') as f:f.write(name+' '+repr(a)+'\\n')
if name=='id':print('0')
elif name=='git':
 if 'status' in a and mode=='dirty':print(' M local-config')
elif name=='docker':
 if a[0]=='inspect':
  template=a[2]
  if '.Config.Env' in template:
   print(json.dumps(['IVORY_STRIPE_KEY=test-only-placeholder'] if mode in ('missing-payment','keep-payment') else []))
   sys.exit(0)
  print('true' if '.State.Running' in template else 'bridebook2026' if 'Labels' in template else os.environ['BRIDEBOOK_DATA_DIR'] if 'Mounts' in template else 'sha256:old-image')
 elif a[0]=='build' and mode=='build':sys.exit(1)
 elif a[0]=='compose' and 'config' in a and mode=='config':sys.exit(1)
 elif a[0]=='compose' and 'config' in a:
  print(json.dumps({'services':{'app':{'environment':{'IVORY_STRIPE_KEY':'test-only-placeholder'} if mode=='keep-payment' else {}}}}))
 elif a[:2]==['exec','-i']:
  sys.stdin.read()
  if mode=='backup':sys.exit(1)
  print('before-studio-123.zip')
 elif a[0]=='run' and mode=='rehearsal':sys.exit(1)
 elif a[0]=='exec':
  if 'app.backups' in a and mode=='recovery':sys.exit(1)
  print('Healthy: Ivory Bridal 2.0.0')
'''
 for name in ('id','git','docker'):
  file=bins/name;file.write_text(fake);file.chmod(0o755)
 env={**os.environ,'PATH':str(bins)+':'+os.environ['PATH'],'FAKE_MODE':mode,'FAKE_LOG':str(log),'BRIDEBOOK_APP_DIR':str(app),'BRIDEBOOK_DATA_DIR':str(data)}
 if mode in ('pilot','rehearsal'):env['IVORY_PWA_PILOT']='1'
 result=subprocess.run(['bash',str(ROOT/'scripts/update-truenas.sh')],env=env,capture_output=True,text=True)
 assert (result.returncode==0)==success,result.stderr
 commands=log.read_text();recreated="'--force-recreate'" in commands
 assert recreated==(success or mode=='recovery')
 if mode in ('pilot','rehearsal'):
  assert 'app.pilot_check' in commands and "'--network', 'none'" in commands
  assert ('app.alerts' in commands)==success
  if success:assert commands.index('app.pilot_check')<commands.index('--force-recreate')<commands.index('app.alerts')
 if mode=='recovery':assert 'healthy' in result.stderr and 'Live data' in result.stderr
 if mode=='missing-payment':
  assert 'Payment settings differ' in result.stderr and "'build'" not in commands
  assert 'test-only-placeholder' not in result.stderr+result.stdout
 if success:assert commands.index("'build'")<commands.index("'exec', '-i'")<commands.index("'--force-recreate'")
 assert (data/'keep').read_text()=='must stay unchanged'


def test_upgrade_backup_is_consistent_and_contains_key_and_uploads(tmp_path):
 data=tmp_path/'data';data.mkdir();(data/'secret.key').write_bytes(b'test-only-key');(data/'uploads').mkdir();(data/'uploads'/'gown.webp').write_bytes(b'test-image')
 with sqlite3.connect(data/'bridebook.sqlite3') as c:c.execute('CREATE TABLE saved(value TEXT)');c.execute("INSERT INTO saved VALUES('keep this')")
 script=(ROOT/'scripts/update-truenas.sh').read_text().split("python - <<'PY'\n",1)[1].split('\nPY\n',1)[0].replace("Path('/data')",'Path('+repr(str(data))+')')
 subprocess.run([os.sys.executable,'-c',script],check=True,capture_output=True)
 archive=next((data/'backups').glob('before-studio-*.zip'))
 assert archive.stat().st_mode&0o777==0o600
 with zipfile.ZipFile(archive) as z:
  assert z.testzip() is None;assert set(z.namelist())=={'bridebook.sqlite3','secret.key','uploads/gown.webp'}
  restored=tmp_path/'snapshot.sqlite3';restored.write_bytes(z.read('bridebook.sqlite3'));assert z.read('secret.key')==b'test-only-key'
 with sqlite3.connect(restored) as c:assert c.execute('SELECT value FROM saved').fetchone()[0]=='keep this'
