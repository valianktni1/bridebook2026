#!/bin/bash
# Install source and build the local image; Dockge remains responsible for starting it.
set -euo pipefail
APP_DIR=/mnt/apps/Bridalbookingapp
REPOSITORY=https://github.com/valianktni1/bridebook2026.git
if [ "$(id -u)" -ne 0 ]; then
  echo 'Run this from the TrueNAS host root shell.' >&2
  exit 1
fi
for tool in git docker; do
  command -v "$tool" >/dev/null || { echo "Missing required command: $tool" >&2; exit 1; }
done
docker info >/dev/null
mkdir -p "$APP_DIR"
if [ -d "$APP_DIR/.git" ]; then
  origin=$(git -C "$APP_DIR" remote get-url origin)
  case "$origin" in
    https://github.com/valianktni1/bridebook2026.git|git@github.com:valianktni1/bridebook2026.git) ;;
    *) echo 'That directory contains a different Git repository. Nothing has been changed.' >&2; exit 1 ;;
  esac
  if [ -n "$(git -C "$APP_DIR" status --porcelain)" ]; then
    echo 'The application directory has local changes. Keep them safe before updating; no files have been overwritten.' >&2
    exit 1
  fi
  git -C "$APP_DIR" pull --ff-only origin main
elif [ -n "$(find "$APP_DIR" -mindepth 1 -maxdepth 1 -print -quit)" ]; then
  echo 'The application directory is not empty and is not this app’s Git checkout. Existing files were kept untouched.' >&2
  echo 'Tell Mark’s assistant what is in /mnt/apps/Bridalbookingapp before continuing.' >&2
  exit 1
else
  git clone --branch main --single-branch "$REPOSITORY" "$APP_DIR"
fi
sh "$APP_DIR/scripts/prepare-data.sh"
docker build -t bridebook2026:1.0.0 "$APP_DIR"
echo
echo 'Image built successfully. In Dockge, open/create bridebook2026, paste the compose.yaml below, and click Deploy.'
echo 'No container has been started or replaced by this installer.'
echo
cat "$APP_DIR/compose.yaml"
echo
echo 'After Dockge starts the container, open https://bridebook.ivorydigital.uk'
echo 'Read your private setup key in your own shell:'
echo 'cat /mnt/photographers_data/Bridalbookingclientdata/bootstrap-token.txt'
