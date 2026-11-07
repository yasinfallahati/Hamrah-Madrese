#!/usr/bin/env bash
# One-shot production setup for Hamyar Madrese on a fresh Ubuntu 22.04/24.04 server.
#
#   sudo DOMAIN=school.example.ir EMAIL=you@example.com bash deploy/install.sh [data.json]
#
# - Installs Python, PostgreSQL, Nginx and Certbot
# - Clones the app to $APP_DIR and runs it with Gunicorn under systemd
# - Creates a PostgreSQL database and a .env with fresh secrets (only on first run)
# - Optionally restores a `manage.py dumpdata` JSON file into the EMPTY database
# - Issues a free Let's Encrypt HTTPS certificate
#
# Re-running is safe: existing database, .env and data are left untouched.
set -euo pipefail

DOMAIN="${DOMAIN:?Set DOMAIN, e.g. DOMAIN=school.example.ir}"
EMAIL="${EMAIL:-}"
WITH_WWW="${WITH_WWW:-0}"            # 1 = also serve www.$DOMAIN (needs a DNS record for it)
REPO="${REPO:-https://github.com/yasinfallahati/salam.git}"
BRANCH="${BRANCH:-main}"
APP_DIR="${APP_DIR:-/srv/hamrah}"
APP_USER="${APP_USER:-hamrah}"
DB_NAME="${DB_NAME:-hamrah}"
DB_USER="${DB_USER:-hamrah}"
APP_PORT="${APP_PORT:-8000}"
WORKERS="${WORKERS:-3}"
DATA_FILE="${1:-}"

log() { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }
as_app() { sudo -u "$APP_USER" -H "$@"; }
manage() { as_app "$APP_DIR/.venv/bin/python" "$APP_DIR/manage.py" "$@"; }

[ "$(id -u)" -eq 0 ] || { echo "Please run with sudo."; exit 1; }
if [ -n "$DATA_FILE" ] && [ ! -r "$DATA_FILE" ]; then
  echo "Data file not found: $DATA_FILE"; exit 1
fi

SERVER_NAMES="$DOMAIN"
[ "$WITH_WWW" = "1" ] && SERVER_NAMES="$DOMAIN www.$DOMAIN"

log "Installing system packages"
export DEBIAN_FRONTEND=noninteractive
apt-get update -q
apt-get install -y -q python3 python3-venv python3-pip git nginx postgresql certbot python3-certbot-nginx

log "Creating app user and fetching code"
id -u "$APP_USER" >/dev/null 2>&1 || useradd --system --create-home --shell /usr/sbin/nologin "$APP_USER"
if [ -d "$APP_DIR/.git" ]; then
  as_app git -C "$APP_DIR" pull --ff-only origin "$BRANCH"
else
  install -d -o "$APP_USER" -g "$APP_USER" "$APP_DIR"
  as_app git clone --branch "$BRANCH" "$REPO" "$APP_DIR"
fi

log "Installing Python dependencies"
[ -x "$APP_DIR/.venv/bin/python" ] || as_app python3 -m venv "$APP_DIR/.venv"
as_app "$APP_DIR/.venv/bin/pip" install -q --upgrade pip
as_app "$APP_DIR/.venv/bin/pip" install -q -r "$APP_DIR/requirements.txt"

log "Preparing PostgreSQL"
systemctl enable --now postgresql
DB_PASS=""
if ! sudo -u postgres psql -tAc "SELECT 1 FROM pg_roles WHERE rolname='$DB_USER'" | grep -q 1; then
  DB_PASS="$(python3 -c 'import secrets; print(secrets.token_hex(24))')"
  sudo -u postgres psql -q -c "CREATE ROLE \"$DB_USER\" LOGIN PASSWORD '$DB_PASS'"
fi
if ! sudo -u postgres psql -tAc "SELECT 1 FROM pg_database WHERE datname='$DB_NAME'" | grep -q 1; then
  sudo -u postgres psql -q -c "CREATE DATABASE \"$DB_NAME\" OWNER \"$DB_USER\""
fi

if [ ! -f "$APP_DIR/.env" ]; then
  log "Writing $APP_DIR/.env"
  if [ -z "$DB_PASS" ]; then
    echo "Database role '$DB_USER' already exists but $APP_DIR/.env is missing."
    echo "Restore the old .env, or reset the role password and write .env by hand."; exit 1
  fi
  SECRET="$(python3 -c 'import secrets; print(secrets.token_urlsafe(64))')"
  ORIGINS="https://$DOMAIN"; HOSTS="$DOMAIN"
  [ "$WITH_WWW" = "1" ] && ORIGINS="$ORIGINS,https://www.$DOMAIN" && HOSTS="$HOSTS,www.$DOMAIN"
  umask 077
  cat > "$APP_DIR/.env" <<EOF
DEBUG=False
SECRET_KEY=$SECRET
ALLOWED_HOSTS=$HOSTS
CSRF_TRUSTED_ORIGINS=$ORIGINS
DATABASE_URL=postgresql://$DB_USER:$DB_PASS@127.0.0.1:5432/$DB_NAME
SECURE_PROXY_SSL_HEADER=True
SMS_PROVIDER=mock
SMS_API_KEY=
SMS_LINE_NUMBER=
EOF
  chown "$APP_USER:$APP_USER" "$APP_DIR/.env"
  umask 022
fi

log "Applying migrations and collecting static files"
manage migrate --noinput
manage collectstatic --noinput -v0

if [ -n "$DATA_FILE" ]; then
  USERS="$(manage shell -c 'from django.contrib.auth import get_user_model as g; print(g().objects.count())' | tail -1)"
  if [ "$USERS" = "0" ]; then
    log "Restoring data from $DATA_FILE"
    install -d -o "$APP_USER" -g "$APP_USER" -m 700 "$APP_DIR/backups"
    install -o "$APP_USER" -g "$APP_USER" -m 600 "$DATA_FILE" "$APP_DIR/backups/initial-import.json"
    manage loaddata "$APP_DIR/backups/initial-import.json"
  else
    log "Database already has $USERS user(s); skipping data import to avoid duplicates"
  fi
fi

log "Configuring Gunicorn service"
cat > /etc/systemd/system/hamrah.service <<EOF
[Unit]
Description=Hamyar Madrese (Gunicorn)
After=network.target postgresql.service

[Service]
User=$APP_USER
Group=$APP_USER
WorkingDirectory=$APP_DIR
ExecStart=$APP_DIR/.venv/bin/gunicorn config.wsgi:application --bind 127.0.0.1:$APP_PORT --workers $WORKERS --timeout 60
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable --now hamrah
systemctl restart hamrah

log "Scheduling the SMS queue and nightly backups"
APP_DIR="$APP_DIR" APP_USER="$APP_USER" bash "$APP_DIR/deploy/schedule.sh"

log "Configuring Nginx"
cat > /etc/nginx/sites-available/hamrah <<EOF
server {
    listen 80;
    server_name $SERVER_NAMES;
    client_max_body_size 10M;

    location / {
        proxy_pass http://127.0.0.1:$APP_PORT;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
        proxy_read_timeout 70s;
    }
}
EOF
ln -sf /etc/nginx/sites-available/hamrah /etc/nginx/sites-enabled/hamrah
rm -f /etc/nginx/sites-enabled/default
nginx -t
systemctl reload nginx

log "Requesting HTTPS certificate"
CERT_DOMAINS=(-d "$DOMAIN")
[ "$WITH_WWW" = "1" ] && CERT_DOMAINS+=(-d "www.$DOMAIN")
if [ -n "$EMAIL" ]; then CERT_MAIL=(-m "$EMAIL"); else CERT_MAIL=(--register-unsafely-without-email); fi
if certbot --nginx --non-interactive --agree-tos --redirect "${CERT_MAIL[@]}" "${CERT_DOMAINS[@]}"; then
  log "Done: https://$DOMAIN"
else
  echo "Certificate request failed. Check that the domain's DNS A record points to this server,"
  echo "then run: sudo certbot --nginx ${CERT_DOMAINS[*]}"
fi
