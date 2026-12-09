#!/bin/sh
# Bring the server up to date with the latest code on GitHub.
# Run on the server:   sudo sh /srv/talisia/app/deploy/update.sh
set -eu

cd /srv/talisia/app
as_talisia() { sudo -u talisia "$@"; }

as_talisia git pull --ff-only
# The front page's version comes from the latest version tag, so the tags are wanted too.
as_talisia git fetch --tags --quiet
as_talisia .venv/bin/pip install --quiet -r requirements.txt
as_talisia .venv/bin/python manage.py backup_database --before-update
as_talisia .venv/bin/python manage.py migrate --noinput
# So that the Worker and Manager groups may use any kind of record the update added.
as_talisia .venv/bin/python manage.py setup_roles
as_talisia .venv/bin/python manage.py collectstatic --noinput
systemctl restart talisia
sleep 2
systemctl --no-pager --lines=0 status talisia
echo "Talisia is updated and running."
