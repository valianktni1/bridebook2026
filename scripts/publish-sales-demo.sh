#!/usr/bin/env bash
set -euo pipefail
app_root=$(cd "$(dirname "$0")/.." && pwd)
container_name=${LEADWEBSITES_CONTAINER:-leadwebsites}
test -s "$app_root/sales-demo/index.html"
docker inspect "$container_name" >/dev/null
script_path="/tmp/ivory-demo-update-$$.mjs"
cleanup(){ docker exec "$container_name" rm -f "$script_path" >/dev/null 2>&1 || true; }
trap cleanup EXIT
docker cp "$app_root/scripts/update-sales-demo.mjs" "$container_name:$script_path" >/dev/null
docker exec -w /app -i "$container_name" node "$script_path" < "$app_root/sales-demo/index.html"
