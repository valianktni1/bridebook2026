#!/bin/bash
# Apply a checked-out release. This never removes or replaces the client data dataset.
set -euo pipefail
APP_DIR=${BRIDEBOOK_APP_DIR:-/mnt/apps/Bridalbookingapp}
DATA_DIR=${BRIDEBOOK_DATA_DIR:-/mnt/photographers_data/Bridalbookingclientdata}
CONTAINER=bridebook2026-app
IMAGE=bridebook2026:1.0.0
COMPOSE_FILE=${1:-$APP_DIR/compose.yaml}
[ "$(id -u)" = 0 ] || { echo 'Run this in the TrueNAS root shell.' >&2; exit 1; }
for tool in git docker python3; do command -v "$tool" >/dev/null || { echo "Missing $tool" >&2; exit 1; }; done
cd "$APP_DIR"
[ -f "$COMPOSE_FILE" ] || { echo 'Compose file not found. Pass the full path of your custom Dockge compose file.' >&2; exit 1; }
[ -z "$(git status --porcelain --untracked-files=normal)" ] || { echo 'Local source changes found. They have been left untouched; review them before updating.' >&2; exit 1; }
[ "$(docker inspect -f '{{.State.Running}}' "$CONTAINER")" = true ] || { echo 'The existing app must be running so a complete consistent backup can be taken.' >&2; exit 1; }
[ "$(docker inspect -f '{{index .Config.Labels "com.docker.compose.project"}}' "$CONTAINER")" = bridebook2026 ] || { echo 'Unexpected Compose project; nothing has been changed.' >&2; exit 1; }
actual_mount=$(docker inspect -f '{{range .Mounts}}{{if eq .Destination "/data"}}{{.Source}}{{end}}{{end}}' "$CONTAINER")
[ "$actual_mount" = "$DATA_DIR" ] || { echo 'Unexpected client-data mount. Nothing has been changed.' >&2; exit 1; }
# A stack may get payment settings from Dockge instead of the checkout's .env.
# Refuse a silent change without printing any configuration values.
docker compose -p bridebook2026 -f "$COMPOSE_FILE" config --format json | python3 -c '
import json,subprocess,sys
target=json.load(sys.stdin)["services"]["app"].get("environment") or {}
active=json.loads(subprocess.check_output(["docker","inspect","-f","{{json .Config.Env}}",sys.argv[1]]))
current=dict(item.split("=",1) for item in active if "=" in item)
for name in ("IVORY_STRIPE_KEY","IVORY_CONNECT_SECRET","IVORY_STRIPE_LIVE","IVORY_CONNECT_ACCOUNTS","IVORY_BOUTIQUE_PRICE","IVORY_BOUTIQUE_KEY","IVORY_BOUTIQUE_TAX","IVORY_BOUTIQUE_LIVE"):
 if current.get(name) and target.get(name)!=current[name]:
  sys.exit("Payment settings differ from the running app. Check your Dockge compose file and environment before updating. The running app is unchanged.")
' "$CONTAINER"
old_image=$(docker inspect -f '{{.Image}}' "$CONTAINER")
safety_tag="bridebook2026:before-studio-$(date -u +%Y%m%d-%H%M%S)"
docker image tag "$old_image" "$safety_tag"
echo "Previous image retained as $safety_tag"
echo 'Building the new image while your current app stays online…'
candidate="bridebook2026:ivory-201-$(date -u +%Y%m%d-%H%M%S)"
docker build -t "$candidate" .
echo 'Taking a complete private backup, including the database, encryption key and uploaded dresses…'
archive=$(docker exec -i "$CONTAINER" python - <<'PY'
import os,sqlite3,tempfile,time,zipfile
from pathlib import Path
root=Path('/data');backups=root/'backups';backups.mkdir(exist_ok=True,mode=0o700)
archive=backups/('before-studio-'+str(time.time_ns())+'.zip')
with tempfile.TemporaryDirectory(dir=backups,prefix='studio-snapshot-') as tmp:
 snapshot=Path(tmp)/'bridebook.sqlite3';source=sqlite3.connect(root/'bridebook.sqlite3');dest=sqlite3.connect(snapshot)
 try:source.backup(dest)
 finally:source.close();dest.close()
 with sqlite3.connect(snapshot) as db:
  if db.execute('PRAGMA integrity_check').fetchone()[0]!='ok':raise RuntimeError('Database integrity check failed; upgrade stopped.')
 # Create privately from the start, even if a host has a permissive umask.
 with open(os.open(archive,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),'wb') as output:
  with zipfile.ZipFile(output,'w',zipfile.ZIP_DEFLATED) as z:
   z.write(snapshot,'bridebook.sqlite3');z.write(root/'secret.key','secret.key')
   for file in (root/'uploads').rglob('*'):
    if file.is_file() and not file.is_symlink():z.write(file,str(file.relative_to(root)))
 with zipfile.ZipFile(archive) as z:
  if z.testzip() is not None:raise RuntimeError('Backup archive verification failed; upgrade stopped.')
print(archive.name)
PY
)
echo "Private backup saved: $DATA_DIR/backups/$archive"
if [ "${IVORY_PWA_PILOT:-0}" = 1 ]; then
 [[ "$archive" =~ ^before-studio-[0-9]+\.zip$ ]] || { echo 'Unexpected backup name.' >&2; exit 1; }
 echo 'Rehearsing the Marks Boutique upgrade against a disposable database copy…'
 docker run --rm --network none --read-only --cap-drop ALL --security-opt no-new-privileges \
   --tmpfs /tmp:rw,nosuid,nodev,size=512m,mode=1777 \
   --mount "type=bind,source=$DATA_DIR/backups/$archive,target=/snapshot.zip,readonly" \
   "$candidate" python -m app.pilot_check /snapshot.zip
fi
docker image tag "$candidate" "$IMAGE"
rollback() {
 echo "Returning to $safety_tag without restoring client data." >&2
 docker image tag "$safety_tag" "$IMAGE"
 docker compose -p bridebook2026 -f "$COMPOSE_FILE" up -d --no-deps --force-recreate app
}
echo 'Starting the updated app. Existing accounts, SMTP settings and shop data are kept.'
docker compose -p bridebook2026 -f "$COMPOSE_FILE" up -d --no-deps --force-recreate app || { rollback; exit 1; }
for attempt in $(seq 1 30); do
 if docker exec "$CONTAINER" python -c "import json,urllib.request; d=json.load(urllib.request.urlopen('http://127.0.0.1:8000/health',timeout=3)); assert d['status']=='ok' and d['version']=='2.0.1'; print('Healthy: Ivory Bridal '+d['version'])" 2>/dev/null; then
  echo 'Verifying recovery from a fresh backup on this NAS…'
  if ! docker exec "$CONTAINER" python -m app.backups check; then
   echo 'The app is healthy, but its isolated recovery check failed. Live data was not restored or replaced. Open System & backups and check disk space/permissions.' >&2
   exit 1
  fi
  if [ "${IVORY_PWA_PILOT:-0}" = 1 ]; then
   docker exec "$CONTAINER" python -m app.alerts pilot
   docker exec "$CONTAINER" python -c "import json,urllib.request; m=json.load(urllib.request.urlopen('http://127.0.0.1:8000/shop/marks-boutique/app.webmanifest',timeout=5)); assert m['start_url']=='/shop/marks-boutique' and m['display']=='standalone'"
   echo 'Marks Boutique pilot enabled. Open App & notifications to send a test.'
  fi
  echo 'Update complete. Refresh https://bridebook.ivorydigital.uk'
  echo 'Shop sign-in: https://bridebook.ivorydigital.uk/shop/marks-boutique'
  echo 'If an older design is cached, reload the page.'
  exit 0
 fi
 sleep 2
done
echo 'The updated app did not pass its health check. Keep the backup; do not restore or delete your data automatically.' >&2
echo "Previous image: $safety_tag" >&2
rollback
exit 1
