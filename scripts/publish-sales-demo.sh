#!/usr/bin/env bash
set -euo pipefail
app_root=$(cd "$(dirname "$0")/.." && pwd)
container_name=${LEADWEBSITES_CONTAINER:-leadwebsites}
test -s "$app_root/sales-demo/index.html"
docker inspect "$container_name" >/dev/null
# Never advertise signup from the shared demo before the working app is upgraded.
docker exec bridebook2026-app python -c "import json,urllib.request; assert json.load(urllib.request.urlopen('http://127.0.0.1:8000/health',timeout=5))['version']=='1.5.0'; assert urllib.request.urlopen('http://127.0.0.1:8000/signup',timeout=5).status==200"
script_path="/tmp/ivory-demo-update-$$.mjs"
cleanup(){ docker exec "$container_name" rm -f "$script_path" >/dev/null 2>&1 || true; }
trap cleanup EXIT
docker cp "$app_root/scripts/update-sales-demo.mjs" "$container_name:$script_path" >/dev/null
docker exec -w /app -i "$container_name" node "$script_path" < "$app_root/sales-demo/index.html"
