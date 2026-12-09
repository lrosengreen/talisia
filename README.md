# Talisia

![A young Talisia princeps tree in a forest, holding a flush of soft pink new leaves above its dark green older ones.](collection/static/collection/talisia-princeps-card.jpg)

**Every plant named, numbered and accounted for.**

Talisia keeps the records of a living plant collection. It is made for small collections
that teach: a greenhouse of around a thousand plants, with more growing outdoors, looked
after by one person or a few. It is used from a phone among the plants and from a
computer at a desk, runs on one small server or a laptop, and keeps everything in a single
file.

It is in daily use for one collection, at [talisia.org](https://talisia.org). This is
version 0.1: young, still changing, and shaped so far by what that one collection needs.

## What it does

- **Records every plant.** Its name, where it came from and when, where it is now, what
  it is worth, and what has happened to it since. Plants that arrived together share an
  accession, and each has a number of its own, such as `LR2026-42/A`.
- **Checks names.** A name is looked up in Kew's World Checklist of Vascular Plants,
  which supplies the author, family and native range, and says when a name is a synonym
  or looks misspelt. Nothing is changed without a person deciding.
- **Brings in spreadsheets.** A collection that lives in a spreadsheet is imported as it
  is, old numbers and all, after a dry run that reports what the import would do.
- **Takes inventory from a phone.** Scan a plant's QR code, or walk through a location
  ticking off what is there. Each check goes into the plant's history, and the phone can
  record where the plant stands.
- **Makes labels.** A file for a Brother P-touch label printer, with the plant's name,
  number and a QR code.
- **Gives every plant a public page.** A visitor who scans a label sees the plant's name,
  family, where it is native, its photos and a few words about it. Its value, source,
  location and history stay private.
- **Flags conservation status.** Whether a species is endangered, threatened or rare is
  shown on its public page. See the caution below.
- **Keeps photos** of each plant, taken from the phone.
- **Reports what the collection is worth**, to those allowed to see values.
- **Is shared.** Several people can work in it, as workers or managers, and a collection
  can have parts that belong to different owners, each with letters of its own in its
  plants' numbers.

Not built yet: a map of the outdoor plants, a public catalogue, and a phone app. The
list is at the end of [DESIGN.md](DESIGN.md).

## How it is made

Talisia is meant to stay simple. It is written in Python with Django, keeps its data in
one SQLite file, and serves plain pages with no build step. It needs no outside service
to run. Two optional features use Anthropic's Claude and need an API key: reading a
nursery label from a photo, and looking up conservation status.

Most of the code was written by Claude, Anthropic's AI model, at the direction of Lars
Rosengreen, who designed Talisia, decides what it should do, and tests it on a real
collection. Every commit in the history says so.

Talisia is an independent personal project, not affiliated with any institution.

## A caution about conservation status

A conservation status in Talisia is found by an AI searching the web: the IUCN Red List,
the US Endangered Species Act, then national and state lists. The answer is saved as
found, without anyone checking it first, and shown to the public. It can be wrong. The
page each answer came from is kept so that it can be checked, and anyone who looks after
the collection can correct a status, after which it is never looked up over. Read
*Conservation status* in [USING.md](USING.md) before relying on it.

## Trying it

On a Mac, with Python 3.13, from a copy of this repository:

    python3.13 -m venv .venv
    .venv/bin/pip install -r requirements.txt
    .venv/bin/python manage.py migrate
    .venv/bin/python manage.py createsuperuser
    .venv/bin/python manage.py runserver

Then open <http://localhost:8000/collection/> and log in. The bare address,
<http://localhost:8000/>, shows only the public front page.

## Documents

| | |
|---|---|
| [USING.md](USING.md) | How to use each part: importing, adding plants, checking names, inventory, labels, photos, logins |
| [DEPLOY.md](DEPLOY.md) | Putting Talisia on a small server with its own address, backups and updates |
| [DESIGN.md](DESIGN.md) | Why it is built the way it is, what has been built and when, and what has not |

## Licence

Talisia is released under the MIT License: see [LICENSE](LICENSE).

The photograph of *Talisia princeps* on the front page and above
(`collection/static/collection/talisia-princeps.webp`, and the crop of it beside that
file) was taken by Lars Rosengreen, who holds its copyright. It is released under the
same MIT License as the rest of Talisia.
