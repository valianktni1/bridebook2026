"""Private backups, isolated recovery verification and a daily scheduler.

Verification restores into a temporary sibling directory. It never opens the live
file for restoration, starts a mail worker, or runs SQL from an uploaded archive.
"""
import argparse,fcntl,hashlib,json,logging,os,re,shutil,sqlite3,stat,tempfile,time,zipfile
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path,PurePosixPath
from cryptography.fernet import Fernet
from . import store
from .booking import TZ
DEFAULT={'enabled':True,'time':'03:00','keep':14}


def private_write(path,data):
 fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
 with os.fdopen(fd,'wb') as output:output.write(data)


@contextmanager
def locked(root):
 folder=root/'backups';folder.mkdir(mode=0o700,exist_ok=True)
 fd=os.open(folder/'.backup.lock',os.O_CREAT|os.O_RDWR,0o600)
 try:
  try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
  except BlockingIOError:raise ValueError('Another backup or recovery check is running. Try again shortly.')
  yield folder
 finally:os.close(fd)


def staged_restore(archive,destination):
 """Extract only this app's expected members, into a NEW empty folder."""
 destination=Path(destination)
 destination.mkdir(mode=0o700,parents=False,exist_ok=False)
 try:
  with zipfile.ZipFile(archive) as z:
   names=z.namelist()
   if len(names)!=len(set(names)):raise ValueError('Backup contains duplicate file names.')
   if not {'bridebook.sqlite3','secret.key'}<=set(names):raise ValueError('Backup is missing its database or encryption key.')
   for info in z.infolist():
    name=info.filename;p=PurePosixPath(name)
    if p.is_absolute() or '..' in p.parts or '\\' in name or not (name in ('bridebook.sqlite3','secret.key','manifest.json') or len(p.parts)>1 and p.parts[0]=='uploads') or stat.S_ISLNK(info.external_attr>>16):raise ValueError('Backup contains an unexpected or unsafe member.')
    if info.is_dir():continue
    target=destination.joinpath(*p.parts);target.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    with z.open(info) as source:
     fd=os.open(target,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
     with os.fdopen(fd,'wb') as output:shutil.copyfileobj(source,output)
  (destination/'uploads').mkdir(mode=0o700,exist_ok=True)
 except:
  shutil.rmtree(destination);raise
 return destination


def inspect_restored(root):
 root=Path(root);key=Fernet((root/'secret.key').read_bytes())
 # mode=ro makes this a verification only. No journal files or migrations.
 with sqlite3.connect((root/'bridebook.sqlite3').resolve().as_uri()+'?mode=ro',uri=True) as c:
  c.row_factory=sqlite3.Row
  if c.execute('PRAGMA integrity_check').fetchone()[0]!='ok':raise ValueError('The restored database failed its integrity check.')
  if c.execute('PRAGMA foreign_key_check').fetchone() is not None:raise ValueError('The restored database has broken record references.')
  counts={table:c.execute('SELECT count(*) FROM '+table).fetchone()[0] for table in ('shops','users','appointments','dresses','invoices')}
  smtp=c.execute("SELECT value FROM settings WHERE key='smtp'").fetchone()
  encrypted=json.loads(smtp[0]).get('password') if smtp else None
  if encrypted:key.decrypt(encrypted.encode())
  for row in c.execute("SELECT image FROM dresses WHERE image!=''"):
   image=PurePosixPath(row[0])
   if len(image.parts)!=1 or image.is_absolute() or image.name in ('.','..') or not (root/'uploads'/image.name).is_file():raise ValueError('The backup is missing an uploaded dress image.')
  for row in c.execute("SELECT value FROM settings WHERE key LIKE 'brand:%'"):
   brand=json.loads(row[0])
   logo=brand.get('logo')
   cover=brand.get('cover')
   if cover and (not re.fullmatch(r'[0-9a-f]{32}\.jpg',cover) or not (root/'uploads'/cover).is_file()):raise ValueError('The backup is missing a booking page photograph.')
   if logo and (not re.fullmatch(r'[0-9a-f]{32}\.png',logo) or not (root/'uploads'/logo).is_file()):raise ValueError('The backup is missing a boutique logo.')
 manifest=root/'manifest.json'
 if manifest.exists():
  metadata=json.loads(manifest.read_text())
  for name,expected in metadata.get('sha256',{}).items():
   p=PurePosixPath(name)
   if p.is_absolute() or '..' in p.parts:raise ValueError('Invalid backup manifest path.')
   path=root.joinpath(*p.parts)
   if not path.is_file() or hash_file(path)!=expected:raise ValueError('A restored file did not match the backup manifest.')
 return {'status':'verified','counts':counts,'smtp_decryption':'checked' if encrypted else 'not configured'}


def hash_file(path):
 value=hashlib.sha256()
 with open(path,'rb') as file:
  for part in iter(lambda:file.read(1024*1024),b''):value.update(part)
 return value.hexdigest()


def verify_archive(archive,root=None):
 folder=Path(root or store.DATA)/'backups'
 with tempfile.TemporaryDirectory(prefix='restore-check-',dir=folder) as work:
  restored=staged_restore(archive,Path(work)/'restored')
  return inspect_restored(restored)


def create_backup(root=None,prefix='manual'):
 root=Path(root or store.DATA)
 if prefix not in ('manual','scheduled','recovery-check'):raise ValueError('Invalid backup type.')
 with locked(root) as folder:
  archive=folder/f'{prefix}-{time.time_ns()}.zip';partial=archive.with_suffix('.partial')
  try:
   with tempfile.TemporaryDirectory(prefix='snapshot-',dir=folder) as work:
    snapshot=Path(work)/'bridebook.sqlite3';private_write(snapshot,b'')
    source=sqlite3.connect((root/'bridebook.sqlite3').resolve().as_uri()+'?mode=ro',uri=True);target=sqlite3.connect(snapshot)
    try:source.backup(target)
    finally:source.close();target.close()
    files={'bridebook.sqlite3':snapshot,'secret.key':root/'secret.key'}
    for image in (root/'uploads').rglob('*'):
     if image.is_file() and not image.is_symlink():files[str(image.relative_to(root))]=image
    private_write(partial,b'')
    with zipfile.ZipFile(partial,'w',zipfile.ZIP_DEFLATED) as z:
     for name,file in files.items():z.write(file,name)
     z.writestr('manifest.json',json.dumps({'format':1,'created':store.now(),'sha256':{name:hash_file(file) for name,file in files.items()}}))
    result=verify_archive(partial,root)
    os.replace(partial,archive)
   return archive,result
  except:
   partial.unlink(missing_ok=True);raise


def record_result(result,kind,archive=None):
 with store.transaction() as c:
  health=store.settings(c,'backup_health',{})
  health.update(last_attempt=store.now(),status=result.get('status','failed'),kind=kind)
  if result.get('status')=='verified':
   health.update(last_success=store.now(),counts=result['counts'],smtp_decryption=result['smtp_decryption'],archive=archive.name if archive else '')
   if kind=='scheduled':health['last_schedule_day']=datetime.now(TZ).date().isoformat()
  store.put(c,'backup_health',health)


def recovery_check():
 archive,result=create_backup(prefix='recovery-check');record_result(result,'recovery check',archive)
 # A check leaves a status record, not a growing collection of duplicate backups.
 archive.unlink(missing_ok=True)
 return result


def tick():
 with store.connect() as c:config={**DEFAULT,**store.settings(c,'backup_schedule',{})};health=store.settings(c,'backup_health',{})
 local=datetime.now(TZ)
 if not config['enabled'] or local.strftime('%H:%M')<config['time'] or health.get('last_schedule_day')==local.date().isoformat():return
 if health.get('status')=='failed' and store.now()-health.get('last_attempt',0)<3600:return
 try:
  archive,result=create_backup(prefix='scheduled');record_result(result,'scheduled',archive)
  # Only this scheduler's archives are pruned, and only after a verified replacement.
  copies=sorted((store.DATA/'backups').glob('scheduled-*.zip'),key=lambda p:p.name,reverse=True)
  for old in copies[int(config['keep']):]:old.unlink()
 except Exception as exc:
  if isinstance(exc,ValueError) and 'Another backup' in str(exc):return
  record_result({'status':'failed'},'scheduled')
  logging.getLogger('bridebook').error('Scheduled backup did not complete (%s)',type(exc).__name__)


def run(stop):
 while not stop.wait(60):
  try:tick()
  except Exception as exc:logging.getLogger('bridebook').error('Backup scheduler could not complete a cycle (%s)',type(exc).__name__)


def main():
 parser=argparse.ArgumentParser(description='Create and verify private Ivory Bridal backups without replacing live data.')
 parser.add_argument('action',choices=['check','create','verify','stage']);parser.add_argument('archive',nargs='?');parser.add_argument('--output',type=Path)
 args=parser.parse_args()
 if args.action=='check':print(json.dumps(recovery_check()));return
 if args.action=='create':
  archive,result=create_backup();print(json.dumps({**result,'archive':str(archive)}));return
 if not args.archive:parser.error('Choose a trusted backup archive.')
 if args.action=='verify':print(json.dumps(verify_archive(Path(args.archive))));return
 if not args.output:parser.error('Use --output with a new, empty review directory. Never use the live dataset.')
 destination=args.output.resolve();live=store.DATA.resolve()
 if destination==live or live.is_relative_to(destination) or destination.is_relative_to(live) and not destination.is_relative_to(live/'backups'):parser.error('Stage recovery outside live data, or inside its backups directory.')
 staged_restore(Path(args.archive),destination);print(json.dumps(inspect_restored(destination)))

if __name__=='__main__':main()
