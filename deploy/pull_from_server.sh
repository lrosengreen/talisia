#!/bin/sh
# Bring the server's database and photos to this computer, to try things out on real data
# without touching the server.
#
# Run on your own computer, in the project folder, with your login on the server:
#
#     sh deploy/pull_from_server.sh you@example.org
#
# It asks once for your password on the server (for sudo), because the data there belongs
# to the talisia account. It REPLACES the local database with the server's; the local one
# is saved in backups/ first. Photos are added to the local photos folder. Nothing on the
# server is changed.
#
#     --yes          do not ask before replacing the local database
#     --from FILE    use an archive fetched earlier instead of going to the server
set -eu

# Where Talisia lives on the server, as DEPLOY.md sets it up.
APP=/srv/talisia/app
DATA=/srv/talisia/data
ARCHIVE=talisia-pull.tar.gz

server="" sure="" archive=""
while [ $# -gt 0 ]; do
    case "$1" in
        --yes) sure=yes ;;
        --from) shift; archive=${1:?--from needs a file} ;;
        -*) echo "Unknown option: $1" >&2; exit 2 ;;
        *) server=$1 ;;
    esac
    shift
done
if [ -z "$server" ] && [ -z "$archive" ]; then
    echo "Say which server: sh deploy/pull_from_server.sh you@example.org" >&2
    exit 2
fi

cd "$(dirname "$0")/.."
python=.venv/bin/python
[ -x "$python" ] || { echo "Run this in the Talisia project folder, where .venv is." >&2; exit 1; }
# Where this computer keeps its database and photos.
data=$(DJANGO_SETTINGS_MODULE=config.settings "$python" -c "from django.conf import settings; print(settings.DATA_DIR)")

if [ -z "$sure" ]; then
    echo "This replaces the local database in $data with the server's."
    echo "The local one is saved in $data/backups first. Stop Talisia here if it is running."
    printf "Go on? [y/N] "
    read -r answer
    case "$answer" in y|Y|yes|Yes) ;; *) echo "Nothing was changed."; exit 0 ;; esac
fi

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

if [ -z "$archive" ]; then
    # On the server, as root: a safe copy of the database, made by Talisia itself, and the
    # photos, put together in one file in your own home folder there.
    remote="
set -e
home=\$(getent passwd \"\$SUDO_USER\" | cut -d: -f6)
copy=\$(mktemp -d)
chown talisia \"\$copy\"
sudo -u talisia $APP/.venv/bin/python $APP/manage.py backup_database --to \"\$copy\" >/dev/null
mv \"\$copy\"/talisia-*.sqlite3 \"\$copy/talisia.sqlite3\"
if [ -d $DATA/photos ]; then
    tar -czf \"\$home/$ARCHIVE\" -C \"\$copy\" talisia.sqlite3 -C $DATA photos
else
    tar -czf \"\$home/$ARCHIVE\" -C \"\$copy\" talisia.sqlite3
fi
chown \"\$SUDO_USER\" \"\$home/$ARCHIVE\"
chmod 600 \"\$home/$ARCHIVE\"
rm -rf \"\$copy\"
"
    echo "Gathering the database and photos on $server ..."
    ssh -t "$server" "sudo sh -c '$remote'"
    echo "Fetching them ..."
    scp -q "$server:$ARCHIVE" "$work/$ARCHIVE"
    ssh "$server" "rm -f $ARCHIVE"
    archive="$work/$ARCHIVE"
fi

mkdir "$work/pulled"
tar -xzf "$archive" -C "$work/pulled"
[ -f "$work/pulled/talisia.sqlite3" ] || { echo "The archive holds no database. Nothing was changed." >&2; exit 1; }

if [ -f "$data/talisia.sqlite3" ]; then
    "$python" manage.py backup_database --to "$data/backups"
fi
rm -f "$data/talisia.sqlite3-wal" "$data/talisia.sqlite3-shm"
mv "$work/pulled/talisia.sqlite3" "$data/talisia.sqlite3"
if [ -d "$work/pulled/photos" ]; then
    mkdir -p "$data/photos"
    cp -R "$work/pulled/photos/." "$data/photos/"
fi

# This computer's code may be newer than the server's.
"$python" manage.py migrate --noinput >/dev/null
DJANGO_SETTINGS_MODULE=config.settings "$python" -c "
import django; django.setup()
from collection.models import Photo, Plant
print(f'This computer now has the server\'s {Plant.objects.count()} plants and {Photo.objects.count()} photos.')
print('Log in here with the same name and password as on the server.')
"
