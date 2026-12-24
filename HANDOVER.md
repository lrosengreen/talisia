# Taking over Talisia

This page is for whoever has to look after Talisia when the person who ran it no longer
can. You do not need to know it already. Parts 1 and 2 need no special knowledge. For the
rest, it helps to have someone with you who is used to typing commands in a terminal.

Talisia keeps the records of a living plant collection, at <https://talisia.org>: what
every plant is, where it came from, where it stands, what it is worth and what has
happened to it, with photos. The QR code on a plant's label opens that plant's page there.

**There is no hurry.** The server runs by itself and needs nothing from day to day. What
would end it is an unpaid bill. So save a copy first, see that the bills are paid, and
then take your time.

This page is public, so it names no accounts or passwords. Those belong on a private sheet
headed *Talisia: private handover sheet*, kept by the owner. Look for it among their
papers or ask the people closest to them.

## 1. Save what is there

Do whichever of these you can, and keep the result in two places.

- **With a login to the website:** open <https://talisia.org/collection/login/> and log in.
  Choose *Utilities* at the top of the page (on a phone it is under *More*), then
  *Download all plants as CSV*. That is a spreadsheet of every plant, which opens
  in Excel or Numbers. It has no photos, and it has values only if your login may see them.
- **With the owner's Mac:** open the Terminal app and type these two lines, with the
  folder Talisia is in and the owner's login name on the server. It asks for that login's
  password.

      cd ~/talisia
      sh deploy/pull_from_server.sh NAME@talisia.org --save ~/Documents

  That saves everything, photos included, in one file whose name starts with `talisia-`
  and ends in `.tar.gz`. This is the backup the rest of this page speaks of.
- **With neither:** look for a backup saved earlier, a file with a name like that. The
  newest is the one to keep.

A backup holds people's logins, what the plants are worth and where they are. Keep it
private.

## 2. Keep the bills paid

| What | If it lapses |
|---|---|
| **The domain name**, talisia.org | The website cannot be reached, the QR code on every printed label stops working, and somebody else can take the name. Names and numbers on the labels can still be read |
| **The server**, at Linode | The website is gone, and the backups Linode keeps of it are deleted with it. It can be set up again from a backup of your own (part 5). If it has only just happened and you have none, write to Linode at once: they may still have a copy for a while |
| **The Anthropic account**, for the API key | Very little: labels are no longer read from photos, the conservation status of new names is no longer looked up, and descriptions are no longer proofread by the button on Edit |

GitHub, where the program is kept, costs nothing. If nobody can get into an account, write
to the company: they deal with accounts whose owner has died or cannot be reached.

## 3. Get in

- **To the website.** An administrator there can make you a login, under *Utilities →
  Edit records → Users*. Tick *Staff status* on it, without which it cannot log in at
  all, and *Superuser status*, so that you are an administrator too; a Manager
  can do nearly everything else, but cannot make logins. If there is no administrator
  left, someone who can get into the server makes a new one with

      sudo -u talisia /srv/talisia/app/.venv/bin/python /srv/talisia/app/manage.py createsuperuser

- **To the server.** It takes no passwords from outside, only an SSH key, and the key is on
  the owner's computer: from there, `ssh NAME@talisia.org` gets in. Without that computer,
  log in to the account at Linode. Its website can set a new password for the server's
  `root` user, for which the server has to be switched off for a moment, and has a console
  that opens the server in the browser.

## 4. Open a backup on a Mac

This needs no server and cannot harm anything: the copy is on that Mac alone.

1. Install Python 3.13 from <https://www.python.org/downloads/>.
2. At <https://github.com/lrosengreen/talisia>, press *Code*, then *Download ZIP*, and
   open the file that arrives. It makes a folder named `talisia-main`.
3. Open the Terminal app and type these lines one at a time. The last one ends with the
   backup's own name and the folder it is in. It says that it replaces the database on
   this computer; there is none yet, so answer `y`.

       cd ~/Downloads/talisia-main
       python3.13 -m venv .venv
       .venv/bin/pip install -r requirements.txt
       sh deploy/pull_from_server.sh --from ~/Downloads/talisia-2026-12-16-193000.tar.gz

4. Make a login for yourself on this copy. Choose a name nobody had; the email can be left
   empty.

       .venv/bin/python manage.py createsuperuser

5. Start it, and open <http://localhost:8000/collection/login/> in a browser on the same Mac:

       .venv/bin/python manage.py runserver

   Ctrl-C in the Terminal window stops it. To start it again later, type the first line of
   step 3 and then the line above.

The photos are in the folder `photos/plants` inside `talisia-main`, one folder for each
plant, named by what the spreadsheet from part 1 has in its *UUID* column.

## 5. Put a backup on a server

- **On the server that is there,** to undo a mistake or go back to an earlier day: see
  *Restoring a backup* in [DEPLOY.md](DEPLOY.md).
- **On a new one,** because the old one is gone: follow [DEPLOY.md](DEPLOY.md) from the
  top. At step 5 it says where the backup goes in. Point the domain name at the new
  server before its step 7, which cannot get the site's certificate until the name has
  arrived there. When step 7 is done, the labels' QR codes work again.

## 6. After that

- **Save a backup now and then,** as in part 1, and keep it somewhere other than the server.
- **How to use Talisia** is in [USING.md](USING.md); everyday commands for the server are in
  [DEPLOY.md](DEPLOY.md).
- **Two lists of plant names are not in a backup,** because they are built, not kept.
  Kew's is fetched again by one command. The list of orchid hybrids is not: it is built
  from a file of the owner's own, which is not part of Talisia. Ask the owner for that
  file, or make one; *Checking names against Kew* and *Making a list of grexes* in
  [USING.md](USING.md) say how. Everything else works without either.
- **To change the program,** make a copy of your own on GitHub. It is free to use and
  change (see [LICENSE](LICENSE)). [DESIGN.md](DESIGN.md) says why it is built as it is.
- **If nobody is to carry it on,** give the spreadsheet and a backup to whoever has the
  plants. Then the server and the domain name can be let go. The spreadsheet and the
  photos are of use for as long as the plants are, with or without Talisia.
