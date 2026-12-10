#!/bin/sh
set -eu
bridebook_data=/mnt/photographers_data/Bridalbookingclientdata
if [ "$(id -u)" -ne 0 ]; then
  echo 'Run this preparation step from a TrueNAS root shell.' >&2
  exit 1
fi
mkdir -p "$bridebook_data"
# Change only this dataset root, never the surrounding datasets or existing files.
chown 568:568 "$bridebook_data"
chmod 700 "$bridebook_data"
echo 'Client data directory prepared for the app user (UID/GID 568).'
