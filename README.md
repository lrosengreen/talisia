# Talisia

A living plant collection inventory for small collections: a greenhouse of around a
thousand plants, plus plants growing outdoors. The design, and the reasons behind it, are
in [DESIGN.md](DESIGN.md).

Built so far: the data model, the editing interface, spreadsheet import, a searchable
plant list with CSV export, the collection value report, inventory checks from a phone,
and label files for a Brother P-touch printer. It runs on a Mac for
development; [DEPLOY.md](DEPLOY.md) explains how to put it on a server.

## Running it

All commands are run from this folder.

    .venv/bin/python manage.py runserver

Then open <http://localhost:8000>, which leads to the plant list at `/collection/`. Stop the
server with Ctrl-C.

The first time, create your own login (a manager account that can do everything):

    .venv/bin/python manage.py createsuperuser

## Importing a spreadsheet

Save the spreadsheet as CSV, then look at what the import would do without saving anything:

    .venv/bin/python manage.py import_csv "path/to/file.csv" --dry-run

The report lists the batches it would group into accessions and anything it could not read.
When it looks right, run the same command without `--dry-run`.

| Option | Effect |
|---|---|
| `--dry-run` | Show the result, save nothing |
| `--replace` | Delete every collection record first, then import. Logins are kept |
| `--no-batches` | One accession per row; no grouping |
| `--year 2027` | Year used in the numbers of plants with no acquisition date |

Importing into a database that already holds plants is refused unless `--replace` is given,
because it would create duplicates. Updating existing plants from a re-imported file is not
built yet.

## Checking plants and printing labels

**Check** in the top bar is for inventory. Scan a plant's QR code with a phone camera, or
find it by number, and tap what you found; or open a location and tick off its plants one
by one. A wrong tap is fixed by checking the plant again.

**Labels** makes a CSV file for the plants that still need a label. In Brother P-touch
Editor, connect that file as the database for a label template and place its columns on
the label; give the `qr_url` column to a QR code object. The columns never change order, so
a template keeps working.

## Logins for other people

    .venv/bin/python manage.py setup_roles

creates two groups, **Worker** and **Manager**. Add people under *Edit records → Users*, tick
*Staff status*, and put each person in one group. Workers can add and edit but cannot delete,
and never see plant values.

## Where things are

| Path | What it is |
|---|---|
| `talisia.sqlite3` | The whole database, one file. Back it up with `manage.py backup_database` |
| `config/settings.py` | Settings, including what changes on a server |
| `deploy/` | Configuration files for running on a server |
| `collection/models.py` | The tables and their fields |
| `collection/choices.py` | Every drop-down list (statuses, groups, event kinds…) |
| `collection/importer.py` | Spreadsheet import |
| `collection/names.py` | Tidying and splitting scientific names |
| `collection/admin.py` | The editing screens |
| `collection/views.py`, `collection/templates/` | The plant list, plant page and value report |
| `collection/tests.py` | Automated checks |

## After changing the data model

    .venv/bin/python manage.py makemigrations
    .venv/bin/python manage.py migrate
    .venv/bin/python manage.py test

## Starting from scratch on another Mac

    python3.13 -m venv .venv
    .venv/bin/pip install -r requirements.txt
    .venv/bin/python manage.py migrate
