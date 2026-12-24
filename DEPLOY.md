# Putting Talisia on a server

This sets up Talisia on a small Linux server (a VPS) at its own domain name with HTTPS.
The examples use `talisia.org`, a server at `SERVER_IP` and an administrator account named
`ADMIN`; substitute your own.

Three pieces run on the server:

| Piece | Job |
|---|---|
| **Caddy** | Answers on the public address, obtains and renews the HTTPS certificate by itself, passes requests on |
| **gunicorn** | Runs Talisia as a background service that only Caddy can reach |
| **SQLite** | The database: one file, no separate database server |

Everything lives under `/srv/talisia`, owned by a user named `talisia` that has no password
and no administrator rights:

| Path | Contents |
|---|---|
| `/srv/talisia/app` | The code, checked out from GitHub |
| `/srv/talisia/app/talisia.env` | The server's settings (domain names, data folder) |
| `/srv/talisia/data` | The database, the secret key, the name lookup file (`names.sqlite3`, about 240 MB), the orchid grex lookup file if one was built (`grexes.sqlite3`), `backups/` and `photos/` |

## Before you start

- **A server** running Ubuntu 26.04 LTS, with 1 GB of memory or more. Ubuntu 24.04 works
  the same way.
- **A firewall** that lets in TCP ports 22 (SSH), 80 and 443 (web) and nothing else.
- **DNS:** an `A` record for `talisia.org` and one for `www.talisia.org`, both pointing at the
  server's IPv4 address. Add `AAAA` records with its IPv6 address if you like. Check from
  your Mac that the name has reached the server before step 7:

      dig +short talisia.org

- **SSH access** with an SSH key, as your own administrator account: an ordinary user that
  is allowed to use `sudo`. Logging in directly as `root` should be switched off (step 1).

Unless a step says otherwise, commands are typed on the server in a root shell. Log in as
your administrator account and start one with:

    sudo -i

## 1. Update the server and install the basics

    apt update && apt upgrade -y
    apt install -y python3-venv git caddy cron

Once you can log in to your administrator account with your SSH key, turn off password
logins and direct `root` logins. Keep your current session open and confirm in a second
terminal that you can still log in and run `sudo -i` before closing it.

    printf "PasswordAuthentication no\nPermitRootLogin no\n" > /etc/ssh/sshd_config.d/10-hardening.conf
    systemctl restart ssh

If you are ever locked out, your provider's web console still lets you in without SSH.

## 2. Create the user and folders

    useradd --system --create-home --home-dir /srv/talisia --shell /bin/bash talisia
    install -d -o talisia -g talisia -m 700 /srv/talisia/data

## 3. Get the code

    sudo -u talisia git clone https://github.com/lrosengreen/talisia.git /srv/talisia/app

The repository is public, so this needs no account and no key.

## 4. Install Talisia

    cd /srv/talisia/app
    sudo -u talisia python3 -m venv .venv
    sudo -u talisia .venv/bin/pip install -r requirements.txt
    sudo -u talisia cp deploy/talisia.env.example talisia.env

The copied file already holds the right address settings for `talisia.org`. Open it with
`sudo -u talisia nano talisia.env` to:

- give `TALISIA_NUMBER_PREFIX` the letters that go in front of your plant numbers, for
  example `LR`, before any plant is entered;
- put `yes` after `TALISIA_NUMBERS_MAY_CHANGE` while the collection is first being
  entered (see "Plant numbers" in `USING.md`);
- change `TALISIA_HOSTS`, only if you are using a different domain name. The first name
  in it is the one printed in the labels' QR codes.

A setting is one line. If a name is in the file twice, the first line counts and the
second is ignored without a word, so change the line that is there and do not add
another.

## 5. The database

**Either** bring the database over from your Mac, logins included. Photos taken on the
Mac do not come along: they are files in its `photos` folder. On the Mac, in the
project folder:

    .venv/bin/python manage.py backup_database --to /tmp/talisia-copy
    scp /tmp/talisia-copy/talisia-*.sqlite3 ADMIN@SERVER_IP:talisia-upload.sqlite3

That puts the file in your administrator account's home folder. Then, on the server, move
it into place:

    install -o talisia -g talisia -m 600 /home/ADMIN/talisia-upload.sqlite3 /srv/talisia/data/talisia.sqlite3
    rm /home/ADMIN/talisia-upload.sqlite3

**Or** start empty. After `migrate`, below, create your login with
`sudo -u talisia .venv/bin/python manage.py createsuperuser`.

**Or** put back a backup that has the photos too, as when a server was lost: see
*Restoring a backup* below. A backup does not hold `talisia.env`, so fill that in first
(step 4).

Whichever it was, finish with these four, from `/srv/talisia/app`:

    sudo -u talisia .venv/bin/python manage.py migrate
    sudo -u talisia .venv/bin/python manage.py setup_roles
    sudo -u talisia .venv/bin/python manage.py collectstatic --noinput
    sudo -u talisia .venv/bin/python manage.py check --deploy

The second makes the Worker and Manager groups (see "Logins for other people" in
`USING.md`). The last one should report no issues.

Then build the name lookup file, which lets Add plant check names and fill in details.
It downloads about 85 MB from the Royal Botanic Gardens, Kew, and takes a minute or two:

    sudo -u talisia .venv/bin/python manage.py build_names

If the collection has orchid hybrids and you have a list of grexes for it, build that
lookup file as well: *Everyday commands*, below, has the lines, and *Making a list of
grexes* in `USING.md` says how such a list is made. Neither lookup file is in a backup,
so both are built again on a new server.

### Optional: an API key for the AI service

Three things use an Anthropic API key (from <https://platform.claude.com>), if the server
has one: Add plant can read a photographed plant label (about a cent each), the
conservation status of each new name is looked up (a few cents each, once per name; see
"Conservation status" in `USING.md`), and a button on Edit proofreads a plant's description
(about a cent a press). Open the settings file in an editor:

    sudo -u talisia nano /srv/talisia/app/talisia.env

add this line with your key, then save (Ctrl-O, Enter) and leave (Ctrl-X):

    ANTHROPIC_API_KEY=your-key-here

(OpenAI's GPT can do these jobs instead of Anthropic's Claude; see *Reading a label from a
photo* in `USING.md`. On the server, install its package first, with
`sudo -u talisia /srv/talisia/app/.venv/bin/pip install "openai>=3,<4"`: with the two
lines in `talisia.env` and no package, Talisia does not start.)

Make the file readable only by Talisia, and restart Talisia if it is already running:

    sudo chmod 600 /srv/talisia/app/talisia.env
    sudo systemctl restart talisia

Typing the key into an editor, as above, keeps it out of the shell's command history.

## 6. Run it as a service

    cp deploy/talisia.service /etc/systemd/system/talisia.service
    systemctl daemon-reload
    systemctl enable --now talisia
    systemctl status talisia --no-pager

It should say `active (running)`. To check that Talisia answers, before the web server is
involved:

    curl -s -o /dev/null -w "%{http_code}\n" -H "Host: talisia.org" -H "X-Forwarded-Proto: https" http://127.0.0.1:8000/collection/admin/login/

This should print `200`.

## 7. Put Caddy in front

    cp deploy/Caddyfile /etc/caddy/Caddyfile

If your domain names differ, change them in that copy, with `nano /etc/caddy/Caddyfile`,
and leave `deploy/Caddyfile` as it is: a file changed inside the code's folder can stop a
later update. Then:

    systemctl reload caddy

Open <https://talisia.org/collection/login/> in a browser and log in. The address to
bookmark is <https://talisia.org/collection/>: it is the plant list for someone logged
in, and for anyone else the public index of the plants, with a small *Log in* at its
foot. The front page at <https://talisia.org> is public too, and has the same *Log in*. The
first visit can take up to a minute while Caddy obtains the certificate. If it does not work, look at `journalctl -u caddy -n 50`;
the usual cause is that the DNS records do not point at the server yet.

## Fetching label files with scp (optional)

A label file can be downloaded in the browser. To fetch it from a terminal instead, have
Talisia save the latest one on the server, in a folder that your own account can read.
The data folder will not do: only Talisia may look in there. Make a folder for it, with
your administrator account's name in place of `ADMIN`:

    sudo install -d -o talisia -g ADMIN -m 750 /srv/talisia-labels

Then add this line to `/srv/talisia/app/talisia.env` (open it as shown above) and restart
Talisia with `sudo systemctl restart talisia`:

    TALISIA_LABEL_FILE_FOLDER=/srv/talisia-labels

From then on, making a label file on the Labels page saves it there as
`talisia-labels.csv`, replacing the one before. So does downloading one again from the
list on that page: the file kept is always the one asked for last. On your own
computer, in the folder your P-touch layout reads from:

    scp ADMIN@SERVER_IP:/srv/talisia-labels/talisia-labels.csv .

The Labels page shows this command and when the file was saved.

## 8. Backups

    cp deploy/talisia.cron /etc/cron.d/talisia

A copy of the database is saved to `/srv/talisia/data/backups` every night and the last 30
are kept. The update script saves a copy of its own before it changes the database, in
`backups/before-updates`, and keeps the last 10 of those; they are apart from the nightly
copies so that a week of many updates cannot push the nightly ones out. All these copies
are on the same disk as the database, so they protect against mistakes, not against
losing the server. Photos of plants are files in
`/srv/talisia/data/photos` and are not part of these copies; a backup of the whole server
covers them. Also turn on your provider's server backups, and now and then save a backup
on your Mac. In the project folder there:

    sh deploy/pull_from_server.sh ADMIN@SERVER_IP --save ~/Documents

It asks once for your password on the server and leaves one file in the folder named, such
as `talisia-2026-12-16-193000.tar.gz`, with the database as it is at that moment and all
the photos. Nothing on the server changes, nor does the Mac's own copy of Talisia. The
file holds everyone's login and the plants' values, so keep it somewhere private. In it is
also `READ-ME-FIRST.txt`, for someone who finds the file and has never heard of Talisia; it
points to [HANDOVER.md](HANDOVER.md).

It does not hold `talisia.env`, which has the API key in it. Keep a copy of that file's
settings somewhere safe as well, such as a password manager.

## Restoring a backup

Copy the backup to the server, from the Mac:

    scp ~/Documents/talisia-2026-12-16-193000.tar.gz ADMIN@SERVER_IP:

and on the server, from your administrator account's home folder:

    sudo sh /srv/talisia/app/deploy/restore.sh talisia-2026-12-16-193000.tar.gz

It checks the backup, says how many plants and photos it holds beside how many Talisia has
now, and asks before changing anything. Then Talisia is away for a few seconds while the
database is replaced. Afterwards delete the copy in your home folder.

- **Everything in the database goes back to the day of the backup,** logins and passwords
  included. What was entered since is no longer in Talisia.
- **It can be undone.** The database from before is kept in `/srv/talisia/data/backups`
  under a name that starts with `before-restore-`, and the script ends by printing the
  command that goes back to it. These copies are not cleared away by themselves.
- **Photos are added and none is deleted.**

The same script takes one of the server's own nightly copies, to undo a mistake. They hold
the database alone, so a photo deleted since then does not come back; the script says how
many are missing. To see which copies there are:

    sudo ls /srv/talisia/data/backups /srv/talisia/data/backups/before-updates

and then, with the name of one of them:

    sudo sh /srv/talisia/app/deploy/restore.sh /srv/talisia/data/backups/NAME.sqlite3

A copy made before an update is one folder further in:
`/srv/talisia/data/backups/before-updates/NAME.sqlite3`.

## Updating the server later

After pushing changes to GitHub from the Mac, on the server:

    sudo sh /srv/talisia/app/deploy/update.sh

It fetches the code, backs up the database, applies any database changes, refreshes the
Worker and Manager groups and restarts Talisia. A batch of conservation lookups that is
running stops at the restart; start it again on the Conservation page.

The version on the front page comes from the latest version tag. So for a new version,
push its tag from the Mac as well, for example `git push origin v0.4`, before running
the update.

Refreshing the groups (`setup_roles`) is what lets their members use a kind of record
that an update added. It sets both groups back to their standard permissions each time,
so a change made to a group by hand does not last past the next update; give a person
something extra on their own login instead.

## A copy of the server's data on your Mac

To try things out on the real collection without touching the server, bring its database
and photos to the Mac. This is the command that saves a backup, without `--save`. In the
project folder there:

    sh deploy/pull_from_server.sh ADMIN@SERVER_IP

It asks whether to go on, and once for your password on the server. Then it replaces the
Mac's database with the
server's (saving the Mac's own in `backups/` first) and adds the photos. Nothing on the
server is changed. Afterwards you log in on the Mac with your name and password from the
server.

## Everyday commands

These work from your own administrator account, in any folder. They spell out full paths
because your account is not allowed into `/srv/talisia`: `cd /srv/talisia/app` fails there
with "Permission denied", and a short path such as `.venv/bin/python` is then not found.

| To | Type |
|---|---|
| See recent errors | `sudo journalctl -u talisia -n 50` |
| Restart Talisia | `sudo systemctl restart talisia` |
| Run a Talisia command | `sudo -u talisia /srv/talisia/app/.venv/bin/python /srv/talisia/app/manage.py COMMAND` |
| Import a spreadsheet | Copy the CSV to the server's `/tmp`, where Talisia's own account can read it: `scp FILE.csv ADMIN@SERVER_IP:/tmp/`. Then run `import_csv /tmp/FILE.csv --dry-run` as above, and again without `--dry-run` when the report looks right |
| Add a second spreadsheet beside the plants already there | Add its subcollection under *Edit records → Subcollections*, back up, copy the CSV to `/tmp` as above, then run `import_csv /tmp/FILE.csv --add --subcollection LETTERS --dry-run` as above, and again without `--dry-run` when the report looks right |
| Back up right now | Run the command `backup_database` as above, or save a backup with the photos on your Mac: see *Backups* |
| Go back to a backup | `sudo sh /srv/talisia/app/deploy/restore.sh BACKUP`: see *Restoring a backup* |
| Get Kew's latest plant names | Run the command `build_names` as above; a few times a year is plenty |
| Suggest and check orchid hybrids from your own list of grexes | Copy the CSV to the server's `/tmp`: `scp FILE.csv ADMIN@SERVER_IP:/tmp/`. Then run `build_grexes /tmp/FILE.csv` as above. No restart is needed. Do the same again when the list has changed. See *A list of orchid grexes* and *Making a list of grexes* in `USING.md` |
| Check every name in the collection against Kew | Run the command `check_names` as above. It only reports. Back up, then run `check_names --save` to record each name's status and fill in blank authors and the like; nothing recorded is replaced and no name is changed |
| Stop numbers changing, once the collection is entered | Remove `TALISIA_NUMBERS_MAY_CHANGE` from `/srv/talisia/app/talisia.env`, then restart Talisia |
| Change how long a name may be before a shorter one is asked for, for labels | Put `TALISIA_LABEL_NAME_LENGTH=40` (or another number; it is 36 without the line) in `/srv/talisia/app/talisia.env`, then restart Talisia. If the file already has such a line, change that one: of two, the first counts |
| Let people without a login see the To do checklist and tick jobs off | Make an address for it, once: `sudo sh -c 'printf "\nTALISIA_TODO_LINK=%s\n" "$(openssl rand -hex 16)" >> /srv/talisia/app/talisia.env'`, then restart Talisia. The To do page shows managers the address to share |
| Shut out everyone who has the To do checklist's address | Remove the `TALISIA_TODO_LINK` line from `/srv/talisia/app/talisia.env`, then restart Talisia. To share it again, make a new address as above |
| Stop visitors adding photos from a plant's public page (temporary, see `collection/visitor_photos.py`) | Put `TALISIA_VISITOR_PHOTOS=off` in `/srv/talisia/app/talisia.env`, then restart Talisia |
| Put in descriptions written outside Talisia, many at once | Copy the CSV file to the server's `/tmp`, where Talisia's own account can read it: `scp FILE.csv ADMIN@SERVER_IP:/tmp/`. Then run the command `import_descriptions /tmp/FILE.csv` as above. The file has the columns `name`, `accession`, `common_name` and `description`: a row with a name gives its description to every accession of that name, and sets the name's common name if the row gives one; a row with an accession number gives it to that accession alone. It only reports. Back up, then run it again with `--save`. A description already there is left alone unless `--replace` is added |
| Give a prefix to plants entered without one | Run the command `set_prefix LR` as above |
| Change a subcollection's letters before its labels are printed | Run the command `set_prefix NEW --was OLD` as above |
| After raising the number of characters, let names that now fit print in full | Run the command `fit_label_names` as above. It says which number it is going by and lists the names that no longer need a name for labels. Back up, then run it again with `--save`: those names print in full, and their plants that already have a label go back among those needing one |
| Give a year to imported plants that have none of their own, before their labels are printed | Run the command `set_year 2014 --subcollection LR` as above, with the year and letters wanted. It only reports. Back up, then run it again with `--save`. Only accessions with no date acquired, no year in the old number and none in the spreadsheet are renumbered |
| Look up the conservation status of every name not looked up yet | Run the command `look_up_conservation` as above. It uses a few cents of API credit per species, waits 30 seconds between searches (`--pause 60` for a minute, `--pause 0` for none), and can be stopped with Ctrl-C and run again; `--limit 100` does a hundred. Names that no plant now in the collection has are left out unless `--all` is added. The Conservation page does the same, up to 100 at a time |
| Let someone in who is told to wait | *Edit records → Wrong passwords*: delete the rows for their login name |
| Get back in when no login works | Set a new password from the server with the command `changepassword NAME` as above; `createsuperuser` makes a new administrator |
| See who and what a backup holds | The copies in `backups/` are ordinary SQLite files; comparing two of them shows what changed between them |

## Not handled yet

- **Passwords still matter.** After repeated wrong passwords a login name, or an internet
  address, has to wait (five for one login
  name, or twenty from one address, in 15 minutes), which makes guessing slow, not
  impossible. Use a long, unique password for every account.
- **No email, by choice.** Talisia sends no mail, so there are no password-reset messages.
  An administrator sets a new password in *Edit records → Users*; a Manager cannot. Everyone
  can change their own under *Utilities → Change password*.
- **Pacific time is built in.** Dates on the pages, and in the names of the nightly
  copies, are in Pacific time whatever the server's clock says (`TIME_ZONE` in
  `config/settings.py`). Elsewhere, change that line.
- **HTTPS-only is remembered for a day.** Browsers are told for one day at a time that the
  site is HTTPS-only (`SECURE_HSTS_SECONDS` in `config/settings.py`). A year is usual once
  HTTPS has been working for a while.
- **Logins can still be switched off.** Edit records refuses to delete the login you are
  using, or the last administrator, but unticking *Active* on a login is not checked.
- **Off-site backups are manual**, as described in step 8.
