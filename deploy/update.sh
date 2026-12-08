#!/usr/bin/env bash
# Pull the latest code and restart the app. Data in PostgreSQL is kept.
#   sudo bash /srv/hamrah/deploy/update.sh
set -euo pipefail
APP_DIR="${APP_DIR:-/srv/hamrah}"
APP_USER="${APP_USER:-hamrah}"
BRANCH="${BRANCH:-main}"
as_app() { sudo -u "$APP_USER" -H "$@"; }

[ "$(id -u)" -eq 0 ] || { echo "Please run with sudo."; exit 1; }
"$APP_DIR/deploy/backup.sh"
as_app git -C "$APP_DIR" pull --ff-only origin "$BRANCH"
as_app "$APP_DIR/.venv/bin/pip" install -q -r "$APP_DIR/requirements.txt"
as_app "$APP_DIR/.venv/bin/python" "$APP_DIR/manage.py" migrate --noinput
as_app "$APP_DIR/.venv/bin/python" "$APP_DIR/manage.py" collectstatic --noinput -v0
APP_DIR="$APP_DIR" APP_USER="$APP_USER" bash "$APP_DIR/deploy/schedule.sh"
systemctl restart hamrah
systemctl is-active --quiet hamrah
# Announce only after the new version has been restarted successfully.
as_app "$APP_DIR/.venv/bin/python" "$APP_DIR/manage.py" announce_release --confirm-deployed || echo "Release SMS skipped."
echo "Updated and restarted."
