#!/usr/bin/env bash
# Write a full JSON backup of all app data to $APP_DIR/backups and keep the newest 30.
#   sudo bash /srv/hamrah/deploy/backup.sh
# deploy/schedule.sh runs it every night at 02:00. The files stay on this server: copy them
# elsewhere too, so a lost server doesn't take the backups with it.
set -euo pipefail
APP_DIR="${APP_DIR:-/srv/hamrah}"
APP_USER="${APP_USER:-hamrah}"
KEEP="${KEEP:-30}"

install -d -o "$APP_USER" -g "$APP_USER" -m 700 "$APP_DIR/backups"
OUT="$APP_DIR/backups/data-$(date +%Y%m%d-%H%M%S).json"
sudo -u "$APP_USER" -H "$APP_DIR/.venv/bin/python" "$APP_DIR/manage.py" dumpdata \
  --natural-foreign --natural-primary \
  -e contenttypes -e auth.permission -e sessions -e admin.logentry \
  --indent 1 -o "$OUT"
ls -1t "$APP_DIR"/backups/data-*.json | tail -n +"$((KEEP + 1))" | xargs -r rm -f
echo "Backup written: $OUT"
