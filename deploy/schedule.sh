#!/usr/bin/env bash
# Install the app's scheduled jobs in /etc/cron.d/hamrah. Safe to run again; install.sh and update.sh call it.
#   sudo bash /srv/hamrah/deploy/schedule.sh
#
# - Every minute: send SMS messages still in the queue (absence texts left over when the SMS panel was slow,
#   and announcements whose page was closed before sending finished).
# - Every minute: disconnect expired online classrooms and retry LiveKit cleanup.
# - Every ten minutes after 13:00: the principal's daily report, once a day.
# - Every night at 02:00: a full JSON backup in $APP_DIR/backups (the newest 30 are kept).
# Output goes to syslog: journalctl -t hamrah-sms -t hamrah-report -t hamrah-backup -t hamrah-classes
set -euo pipefail
APP_DIR="${APP_DIR:-/srv/hamrah}"
APP_USER="${APP_USER:-hamrah}"

[ "$(id -u)" -eq 0 ] || { echo "Please run with sudo."; exit 1; }
install -d -o "$APP_USER" -g "$APP_USER" -m 700 "$APP_DIR/var"

cat > /etc/cron.d/hamrah <<EOF
# Managed by $APP_DIR/deploy/schedule.sh; edits here are overwritten.
SHELL=/bin/bash
PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
* * * * * $APP_USER cd $APP_DIR && flock -n $APP_DIR/var/send-sms.lock .venv/bin/python manage.py send_queued_sms 2>&1 | logger -t hamrah-sms
* * * * * $APP_USER cd $APP_DIR && flock -n $APP_DIR/var/online-classes.lock .venv/bin/python manage.py cleanup_online_classes 2>&1 | logger -t hamrah-classes
*/10 * * * * $APP_USER cd $APP_DIR && flock -n $APP_DIR/var/report.lock .venv/bin/python manage.py send_principal_reports 2>&1 | logger -t hamrah-report
0 2 * * * root APP_DIR=$APP_DIR APP_USER=$APP_USER bash $APP_DIR/deploy/backup.sh 2>&1 | logger -t hamrah-backup
EOF
chmod 644 /etc/cron.d/hamrah
echo "Scheduled jobs written to /etc/cron.d/hamrah"
