#!/usr/bin/env bash
set -euo pipefail
app_root=$(cd "$(dirname "$0")/.." && pwd)
container_name=${LEADWEBSITES_CONTAINER:-leadwebsites}
test -s "$app_root/sales-demo/index.html"
docker inspect "$container_name" >/dev/null
# Never advertise signup from the shared demo before the working app is upgraded.
docker exec bridebook2026-app python -c "import json,urllib.request; assert json.load(urllib.request.urlopen('http://127.0.0.1:8000/health',timeout=5))['version']=='1.5.0'; assert urllib.request.urlopen('http://127.0.0.1:8000/signup',timeout=5).status==200"
# Pass code as an argument and HTML over stdin. Docker's archive-copy endpoint
# rejects read-only root filesystems, even when /tmp is a writable tmpfs.
update_script=$(cat "$app_root/scripts/update-sales-demo.mjs")
docker exec -w /app -i "$container_name" node --input-type=module -e "$update_script" < "$app_root/sales-demo/index.html"
