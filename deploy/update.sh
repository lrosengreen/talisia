#!/bin/sh
# Bring the server up to date with the latest code on GitHub.
# Run as root on the server:   sh /srv/talisia/app/deploy/update.sh
set -eu

cd /srv/talisia/app
as_talisia() { sudo -H -u talisia "$@"; }

as_talisia git pull --ff-only
as_talisia .venv/bin/pip install --quiet -r requirements.txt
as_talisia .venv/bin/python manage.py backup_database
as_talisia .venv/bin/python manage.py migrate --noinput
as_talisia .venv/bin/python manage.py collectstatic --noinput
systemctl restart talisia
sleep 2
systemctl --no-pager --lines=0 status talisia
echo "Talisia is updated and running."
