"""Run UI checks against a disposable local instance, never a deployment."""
import os,sys,tempfile,subprocess,time,urllib.request
from pathlib import Path
root=Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory(prefix='bridebook-browser-data-') as data:
 env=os.environ.copy();env.update(DATA_DIR=data,BROWSER_PYTHON=sys.executable,COOKIE_SECURE='false',MAIL_WORKER='false',BACKUP_WORKER='false',PUBLIC_URL='http://127.0.0.1:18768',ALLOWED_HOSTS='127.0.0.1,localhost,testserver',BROWSER_BASE='http://127.0.0.1:18768')
 server=subprocess.Popen([sys.executable,'-m','uvicorn','app.main:app','--host','127.0.0.1','--port','18768','--no-access-log'],cwd=root,env=env,stdout=subprocess.DEVNULL)
 try:
  for _ in range(60):
   try:urllib.request.urlopen(env['BROWSER_BASE']+'/health',timeout=1);break
   except Exception:
    if server.poll() is not None:raise RuntimeError('The test server did not start.')
    time.sleep(.2)
  env['BROWSER_SETUP_KEY']=(Path(data)/'bootstrap-token.txt').read_text()
  subprocess.run(['node','tests/browser.cjs'],cwd=root,env=env,check=True)
 finally:server.terminate();server.wait(timeout=20)
