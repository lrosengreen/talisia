#!/bin/sh
# Put a backup back on the server: the database, and the photos if the backup has them.
# Run on the server:
#
#     sudo sh /srv/talisia/app/deploy/restore.sh BACKUP
#
# BACKUP is either a file made on your own computer by pull_from_server.sh --save (its name
# ends in .tar.gz; the database and the photos), or one of the copies in the server's
# data folder, under backups/ (.sqlite3; the database alone).
#
# The backup is checked, and brought up to date with the code, before anything is touched.
# Then it says what the backup holds and asks. Talisia is stopped for a few seconds while
# the database is replaced. The database that was there is kept in backups/, so a restore
# can itself be undone with this script. Photos are added; none is deleted.
set -eu

file=${1:-}
if [ -z "$file" ]; then
    echo "Say which backup: sudo sh /srv/talisia/app/deploy/restore.sh BACKUP" >&2
    exit 2
fi
if [ "$(id -u)" -ne 0 ]; then echo "Run this with sudo." >&2; exit 2; fi
if [ ! -f "$file" ]; then echo "There is no file $file." >&2; exit 2; fi
case "$file" in /*) ;; *) file=$PWD/$file ;; esac

cd "$(dirname "$0")/.."
as_talisia() { sudo -u talisia "$@"; }
# Python with Talisia's settings, working on the data folder named first.
python_on() {
    folder=$1; shift
    as_talisia env TALISIA_DATA_DIR="$folder" DJANGO_SETTINGS_MODULE=config.settings .venv/bin/python "$@"
}
count() {
    python_on "$1" -c "
import django; django.setup()
from collection.models import Photo, Plant
print(f'{Plant.objects.count()} plants and {Photo.objects.count()} photos')
"
}
data=$(as_talisia env DJANGO_SETTINGS_MODULE=config.settings .venv/bin/python -c "from django.conf import settings; print(settings.DATA_DIR)")

# Whatever goes wrong from here on, the unpacked backup is cleared away, and Talisia is
# started again if it had been stopped.
work=$(as_talisia mktemp -d "$data/restoring.XXXXXX")
stopped=""
finish() {
    rm -rf "$work"
    if [ -n "$stopped" ]; then
        echo "The restore did not finish. Starting Talisia again." >&2
        systemctl start talisia
    fi
}
trap finish EXIT
trap 'exit 1' HUP INT TERM

echo "Checking the backup ..."
case "$file" in
    *.sqlite3) as_talisia tee "$work/talisia.sqlite3" < "$file" > /dev/null ;;
    *) as_talisia tar -xzf - -C "$work" < "$file" ;;
esac || { echo "The backup cannot be read to the end. Nothing was changed." >&2; exit 1; }
if [ ! -f "$work/talisia.sqlite3" ]; then echo "There is no database in it. Nothing was changed." >&2; exit 1; fi
as_talisia .venv/bin/python -c "
import sqlite3, sys
try:
    database = sqlite3.connect(sys.argv[1])
    result = database.execute('pragma integrity_check').fetchone()[0]
    database.execute('select count(*) from collection_plant')
except sqlite3.DatabaseError as error:
    result = error
if result != 'ok':
    sys.exit(f'Its database cannot be used ({result}). Nothing was changed.')
" "$work/talisia.sqlite3"
# The same two steps as in update.sh: the code may be newer than the backup.
python_on "$work" manage.py migrate --noinput > /dev/null
python_on "$work" manage.py setup_roles > /dev/null

echo "The backup holds $(count "$work")."
if [ -f "$data/talisia.sqlite3" ]; then
    now=$(count "$data" 2> /dev/null) || now="a database that cannot be read"
    echo "Talisia has $now at the moment. The backup's database takes its place, logins"
    echo "and passwords included, and anything entered since the backup was made is gone from Talisia."
fi
printf "Go on? [y/N] "
read -r answer
case "$answer" in y|Y|yes|Yes) ;; *) echo "Nothing was changed."; exit 0 ;; esac

if [ -d "$work/photos" ]; then as_talisia cp -R "$work/photos" "$data/"; fi

# On a new server the service may not be set up yet.
service=""
if systemctl cat talisia > /dev/null 2>&1; then
    service=yes stopped=yes
    systemctl stop talisia
fi

# SQLite keeps the latest changes in a file of their own, ending in -wal. Left behind, it
# would be taken for part of the new database and damage it. Opening the old database
# folds those changes in; one too damaged for that is kept together with them.
kept=""
if [ -f "$data/talisia.sqlite3" ]; then
    as_talisia .venv/bin/python -c "
import sqlite3, sys
sqlite3.connect(sys.argv[1]).execute('pragma wal_checkpoint(truncate)')
" "$data/talisia.sqlite3" 2> /dev/null || true
    kept="$data/backups/before-restore-$(date +%Y-%m-%d-%H%M%S).sqlite3"
    as_talisia mkdir -p "$data/backups"
    # A second name for the same file, so that there is no moment without a database.
    as_talisia ln "$data/talisia.sqlite3" "$kept"
    for end in -wal -shm; do
        if [ -f "$data/talisia.sqlite3$end" ]; then as_talisia mv "$data/talisia.sqlite3$end" "$kept$end"; fi
    done
fi
as_talisia mv -f "$work/talisia.sqlite3" "$data/talisia.sqlite3"

if [ -n "$service" ]; then
    stopped=""
    systemctl start talisia
    sleep 2
    systemctl --no-pager --lines=0 status talisia
fi

echo "Restored. Talisia now has $(count "$data")."
python_on "$data" -c "
import django; django.setup()
from collection.models import Photo
missing = sum(not photo.image.storage.exists(photo.image.name) for photo in Photo.objects.all())
if missing:
    print(f'The files of {missing} of those photos are not on this server, so they will not show.')
"
if [ -n "$kept" ]; then
    echo "The database from before is kept. To go back to it:"
    echo "    sudo sh $PWD/deploy/restore.sh $kept"
fi
