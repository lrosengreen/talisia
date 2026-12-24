import importlib.util
import io
import os
import sqlite3
import tempfile
from datetime import date, datetime, time, timedelta
from types import SimpleNamespace
from unittest import mock, skipUnless
from decimal import Decimal
from pathlib import Path

from django.contrib.auth.models import Permission, User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import RequestFactory, TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from . import ai, checklist, conservation, describer, grexes, label_reader, logins, merging, spring_cleaning
from .family_groups import group_for
from .importer import ImportProblem, decode, run_import
from .models import (
    CARD_HOLDS, Accession, Event, Family, Location, LoginFailure, Photo, Plant, Source, Subcollection, Taxon,
    conservation_level,
)
from .names import clean_name, clean_range, grex_of, parse_name, split_grex


def moment(*when):
    """A moment at which a label file was made: year, month, day and, if wanted, the time."""
    return timezone.make_aware(datetime(*when))


def label_file_of(plant):
    """The label file a plant is in, as a link or form on the Labels page names it: the
    moment it was made, in seconds."""
    return int(Plant.objects.get(pk=plant.pk).label_exported_on.timestamp())


class NameTests(TestCase):
    def check(self, raw, botanical, cultivar="", hybrid=False, qualifier=""):
        parsed = parse_name(raw)
        self.assertEqual(parsed["botanical_name"], botanical, raw)
        self.assertEqual(parsed["cultivar"], cultivar, raw)
        self.assertEqual(parsed["is_hybrid"], hybrid, raw)
        self.assertEqual(parsed["qualifier"], qualifier, raw)

    def test_plain_binomial(self):
        self.check("Carica papaya", "Carica papaya")

    def test_cultivars(self):
        self.check("Alocasia baginda 'Dragon Scale'", "Alocasia baginda", "'Dragon Scale'")
        self.check("Epiphyllum 'Rose of Lancaster'", "Epiphyllum", "'Rose of Lancaster'")
        self.check('Medinilla alata "Lalique"', "Medinilla alata", "'Lalique'")
        self.check("Begonia ‘Neon Splash’", "Begonia", "'Neon Splash'")

    def test_hybrids(self):
        self.check("Citrus x junos", "Citrus × junos", hybrid=True)
        self.check("Iris _ germanica 'Sambuca'", "Iris × germanica", "'Sambuca'", hybrid=True)
        self.check("Rhododendron laetum x zoelleri", "Rhododendron laetum × zoelleri", hybrid=True)

    def test_a_hybrid_genus_with_its_sign_in_front(self):
        # Before a species the sign stays, however it was typed.
        self.check("× Fatshedera lizei", "× Fatshedera lizei", hybrid=True)
        self.check("x Fatshedera lizei 'Variegata'", "× Fatshedera lizei", "'Variegata'", hybrid=True)
        self.check("×Fatshedera lizei", "× Fatshedera lizei", hybrid=True)
        self.check("× Fatshedera cf. lizei", "× Fatshedera lizei", hybrid=True, qualifier="cf.")
        # With no species the name is a grex or a cultivar on the genus, written without it.
        for typed, full, rest in [
            ("× Brassocattleya Maikai 'Mayumi'", "Brassocattleya Maikai 'Mayumi'", "Maikai 'Mayumi'"),
            ("x Brassocattleya 'Maikai'", "Brassocattleya 'Maikai'", "'Maikai'"),
            ("× Graptoveria sp.", "Graptoveria sp.", "sp."),
            ("× Brassocattleya", "Brassocattleya", ""),
        ]:
            self.check(typed, full.split(" ")[0], rest)
            self.assertEqual(parse_name(typed)["full_name"], full)
        # A sign before something that is no genus is left where it is, and an x that
        # begins a name is a letter.
        self.assertEqual(parse_name("× nothing here")["botanical_name"], "")
        self.check("Xanthosoma sagittifolium", "Xanthosoma sagittifolium")

    def test_cross_between_clones_is_not_a_hybrid_name(self):
        self.check(
            "Coryanthes alborosea 'purple bat' x 'dark butterfly'",
            "Coryanthes alborosea", "'purple bat' × 'dark butterfly'",
        )

    def test_grex_and_abbreviated_genus(self):
        self.check("Blc. Tainan Gold", "Blc.", "Tainan Gold")
        self.check("Cattleya Lake Tahoe 'Blue Sky'", "Cattleya", "Lake Tahoe 'Blue Sky'")

    def test_infraspecific(self):
        self.check("Cattleya maxima var. coerulea", "Cattleya maxima var. coerulea")

    def test_doubt_markers(self):
        self.check("Coryanthes bruchmuelleri(?)", "Coryanthes bruchmuelleri", qualifier="?")
        self.check("Dendrochilum cf. stenophyllum", "Dendrochilum stenophyllum", qualifier="cf.")

    def test_trailing_codes_and_spaces(self):
        self.check("Angraecum longicalcar NFS", "Angraecum longicalcar", "NFS")
        self.assertEqual(clean_name("Dracula simia "), "Dracula simia")

    def test_range_dash_restored(self):
        self.assertEqual(clean_range("C. America (Guatemala _ Panama)"),
                         "C. America (Guatemala – Panama)")


class NumberTests(TestCase):
    def setUp(self):
        self.taxon = Taxon.objects.create(full_name="Carica papaya")

    def test_numbers_are_assigned_and_formatted(self):
        first = Accession.objects.create(year=2027, taxon=self.taxon)
        second = Accession.objects.create(year=2027, taxon=self.taxon)
        self.assertEqual((first.number, second.number), ("2027-1", "2027-2"))
        plants = [Plant.objects.create(accession=first) for _ in range(2)]
        self.assertEqual([p.number for p in plants], ["2027-1/A", "2027-1/B"])

    def test_plant_letters_skip_i_and_o_and_continue_past_z(self):
        from .models import plant_letters
        self.assertEqual([plant_letters(n) for n in (1, 8, 9, 14, 24, 25, 26, 48, 49)],
                         ["A", "H", "J", "P", "Z", "AA", "AB", "AZ", "BA"])

    def test_plants_sort_by_number_not_as_text(self):
        for serial in (9, 10, 100):
            Plant.objects.create(accession=Accession.objects.create(year=2027, serial=serial, taxon=self.taxon))
        self.assertEqual([p.number for p in Plant.objects.all()], ["2027-9/A", "2027-10/A", "2027-100/A"])

    def test_plants_follow_a_renumbered_accession(self):
        accession = Accession.objects.create(year=2027, serial=4, taxon=self.taxon)
        plants = [Plant.objects.create(accession=accession) for _ in range(2)]
        accession.serial = 42
        accession.save()
        self.assertEqual(sorted(Plant.objects.values_list("number", flat=True)), ["2027-42/A", "2027-42/B"])

    def test_serials_restart_each_year(self):
        Accession.objects.create(year=2026, serial=41, taxon=self.taxon)
        self.assertEqual(Accession.objects.create(year=2026, taxon=self.taxon).number, "2026-42")
        self.assertEqual(Accession.objects.create(year=2027, taxon=self.taxon).number, "2027-1")

    def test_new_accessions_start_in_the_current_year(self):
        year = timezone.localdate().year
        self.assertEqual(Accession.objects.create(taxon=self.taxon).number, f"{year}-1")
        self.client.force_login(User.objects.create_superuser("boss", password="x"))
        form = self.client.get(reverse("admin:collection_accession_add")).context["adminform"].form
        self.assertEqual(form["year"].value(), year)


PERSONAL = (
    "Acession,ScientificName,CommonName,Family,Group,WhereNative,DateAcquired,AcquiredFrom,Value,Notes,Status\r\n"
    "2,Utricularia bisquamata,bladderwort,Lentibulariaceae,Eudicot,southern Africa,07/22/2015,California Carnivores,$7.95,,\r\n"
    "663,Welwitschia mirabilis,,Welwitschiaceae,Gnetophyte,Namibia,10/29/2020,Desert Seed Co.,$13.10,from seed,\r\n"
    "664,Welwitschia mirabilis,,Welwitschiaceae,Gnetophyte,Namibia,10/29/2020,Desert Seed Co.,$13.10,from seed,alive\r\n"
    "782,Iris _ germanica ‘Sambuca’,bearded iris,Iridaceae,Monocot,,09/01/2022,Nola’s Iris Garden,\"$1,012.00\",,donated\r\n"
    "931,Coryanthes bruchmuelleri(?),bucket orchid,Orchidaceae,Monocot,,06/06/2024,LOC,$80.00,,alive (@Office)\r\n"
)

WITH_ROOMS = (
    "﻿Loc,Serial,Accession,Scientific Name,Common Name,Family,Group,Where Native,Date Acquired,"
    "Acquired From,Value,Conservation Status,California,Notes\r\n"
    "R1,1988,1988,Coffea arabica,coffee,Rubiaceae,Eudicots,,,,,,,\r\n"
    "R1,1989,1989,Coffea arabica,coffee,Rubiaceae,Eudicots,,,,,,,\r\n"
    "R1,1991,1991,Piper nigrum ,,Piperaceae,Magnoliids,,,,,,,\r\n"
    "R2,3001,2019-31,Quercus durata,leather oak,Fagaceae,Eudicots,California,,,,CNPS 1B.2,yes,\r\n"
    "R2,3002,2019-142,Quercus agrifolia,coast live oak,Fagaceae,Eudicots,California,03/01/2019,,,,yes,\r\n"
    "R2,3003,3003,Quercus lobata,valley oak,Fagaceae,Eudicots,California,04/01/2019,,,,yes,\r\n"
)


def write_csv(text, encoding):
    handle = tempfile.NamedTemporaryFile("wb", suffix=".csv", delete=False)
    handle.write(text.encode(encoding))
    handle.close()
    return handle.name


class ImportTests(TestCase):
    def test_personal_file_in_mac_roman(self):
        report = run_import(write_csv(PERSONAL, "mac_roman"))
        self.assertEqual(report.encoding, "Mac Roman")
        self.assertEqual((report.plants, report.accessions), (5, 4))

        batch = Plant.objects.filter(legacy_number__in=["663", "664"]).order_by("number")
        self.assertEqual([p.number for p in batch], ["2020-1/A", "2020-1/B"])
        self.assertEqual(batch[0].value, Decimal("13.10"))

        iris = Plant.objects.get(legacy_number="782")
        taxon = iris.accession.taxon
        self.assertEqual(taxon.full_name, "Iris × germanica 'Sambuca'")
        self.assertTrue(taxon.is_hybrid)
        self.assertEqual(iris.status, "donated")
        self.assertEqual(iris.value, Decimal("1012.00"))
        self.assertEqual(iris.accession.source.name, "Nola's Iris Garden")

        doubtful = Plant.objects.get(legacy_number="931")
        self.assertEqual(doubtful.accession.id_qualifier, "?")
        self.assertEqual(doubtful.status, "alive")
        self.assertEqual(doubtful.location.name, "Office")
        self.assertEqual(Family.objects.get(name="Orchidaceae").group, "monocot")

    def test_file_with_rooms(self):
        report = run_import(write_csv(WITH_ROOMS, "utf-8"), import_year=2027)
        self.assertEqual(report.encoding, "UTF-8")
        self.assertEqual(report.ignored_columns, ["Serial"])
        number = lambda legacy: Plant.objects.get(legacy_number=legacy).number  # noqa: E731

        # Undated consecutive rows of one name form a batch in the import year.
        self.assertEqual((number("1988"), number("1989")), ("2027-1/A", "2027-1/B"))
        self.assertEqual(number("1991"), "2027-2/A")
        # Legacy numbers with a year keep it; serial-like years are not read as years.
        self.assertEqual(number("2019-31"), "2019-31/A")
        self.assertEqual(number("2019-142"), "2019-142/A")
        # A dated plant with a plain serial goes above the numbers already taken that year.
        self.assertEqual(number("3003"), "2019-143/A")

        room = Plant.objects.get(legacy_number="1988").location
        self.assertEqual(room.path, "Greenhouse > R1")
        self.assertEqual(Family.objects.get(name="Piperaceae").group, "magnoliid")
        oak = Taxon.objects.get(full_name="Quercus durata")
        self.assertTrue(oak.california_native)
        # What the file says the status is is kept to compare, and the name is looked up.
        self.assertEqual((oak.conservation_claimed, oak.conservation_status, oak.conservation_checked), ("CNPS 1B.2", "", None))
        self.assertEqual(Taxon.objects.get(full_name="Piper nigrum").botanical_name, "Piper nigrum")

    def test_dry_run_saves_nothing(self):
        report = run_import(write_csv(WITH_ROOMS, "utf-8"), dry_run=True)
        self.assertEqual(report.plants, 6)
        self.assertFalse(Plant.objects.exists())
        self.assertFalse(Location.objects.exists())

    def test_second_import_refused_unless_replacing(self):
        path = write_csv(WITH_ROOMS, "utf-8")
        run_import(path)
        with self.assertRaises(ImportProblem):
            run_import(path)
        run_import(path, replace=True)
        self.assertEqual(Plant.objects.count(), 6)

    def test_windows_encoding_is_recognised(self):
        self.assertEqual(decode("Andy’s Orchids, Chimantá".encode("cp1252"))[1], "Windows-1252")


class PageTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        run_import(write_csv(PERSONAL, "mac_roman"))
        cls.worker = User.objects.create_user("worker", password="x", is_staff=True)
        cls.manager = User.objects.create_user("manager", password="x", is_staff=True)
        cls.manager.user_permissions.add(Permission.objects.get(codename="view_values"))

    def test_login_required(self):
        # The working pages ask for a login. /collection/ itself shows someone who is not
        # logged in the public index (PublicIndexTests), and the plant list to anyone who is.
        for name in ("add_plant", "check", "labels", "cards", "todo_list", "conservation", "utilities", "value_report"):
            address = reverse(name)
            self.assertRedirects(
                self.client.get(address), f"{reverse('admin:login')}?next={address}",
                fetch_redirect_response=False, msg_prefix=name,
            )
        plant = Plant.objects.first()
        for name in ("plant_detail", "edit_plant"):
            self.assertEqual(self.client.get(reverse(name, args=[plant.pk])).status_code, 302, name)
        self.assertTemplateUsed(self.client.get(reverse("plant_list")), "collection/public_index.html")
        self.client.force_login(self.worker)
        self.assertTemplateUsed(self.client.get(reverse("plant_list")), "collection/plant_list.html")

    def test_list_hides_plants_that_left(self):
        self.client.force_login(self.worker)
        page = self.client.get(reverse("plant_list"))
        self.assertContains(page, "4 plants")
        self.assertNotContains(page, "Sambuca")
        self.assertContains(self.client.get(reverse("plant_list"), {"status": "all"}), "Sambuca")

    def test_the_filter_menus_fold_away_on_a_phone_unless_one_is_in_use(self):
        self.client.force_login(self.worker)
        page = self.client.get(reverse("plant_list"), {"q": "welwitschia"})
        self.assertContains(page, '<form class="filters" id="plant-filters" method="get">')
        self.assertContains(page, '<button type="button" class="link fold" aria-expanded="true">Filters</button>', html=True)
        from .views import FILTERS
        in_use = {
            "status": "all", "sub": Subcollection.default().pk, "location": Location.objects.first().pk,
            "group": "monocot", "family": Family.objects.first().pk, "check": "never", "missing": "location",
        }
        self.assertEqual(set(in_use), set(FILTERS))
        for name, value in in_use.items():
            if name != "sub":  # only shown in a collection with subcollections
                self.assertContains(page, f'<select name="{name}"')
            filtered = self.client.get(reverse("plant_list"), {name: value})
            self.assertContains(filtered, '<form class="filters open" id="plant-filters" method="get">', msg_prefix=name)

    def test_search_by_old_number_and_name(self):
        self.client.force_login(self.worker)
        self.assertContains(self.client.get(reverse("plant_list"), {"q": "664"}), "1 plant<")
        self.assertContains(self.client.get(reverse("plant_list"), {"q": "welwitschia"}), "2 plants")

    def test_values_hidden_from_workers(self):
        plant = Plant.objects.get(legacy_number="2")
        self.client.force_login(self.worker)
        self.assertNotContains(self.client.get(plant.get_absolute_url()), "7.95")
        self.assertEqual(self.client.get(reverse("value_report")).status_code, 403)
        export = self.client.get(reverse("plant_list"), {"format": "csv"}).content.decode()
        self.assertNotIn("7.95", export)

    def test_manager_sees_values(self):
        plant = Plant.objects.get(legacy_number="2")
        self.client.force_login(self.manager)
        self.assertContains(self.client.get(plant.get_absolute_url()), "7.95")
        # Living plants only: 7.95 + 13.10 + 13.10 + 80.00; the donated iris is left out.
        self.assertContains(self.client.get(reverse("value_report")), "$114.15")
        export = self.client.get(reverse("plant_list"), {"format": "csv"}).content.decode("utf-8-sig")
        self.assertIn("2015-1/A,2,Utricularia bisquamata", export)

    def test_addresses(self):
        self.assertEqual(reverse("plant_list"), "/collection/")
        self.assertEqual(reverse("value_report"), "/collection/value/")
        self.assertEqual(reverse("admin:index"), "/collection/admin/")
        plant = Plant.objects.first()
        self.assertEqual(plant.get_absolute_url(), f"/collection/plants/{plant.pk}/")
        # The QR link stays at the top level.
        self.assertEqual(reverse("plant_by_qr", args=[plant.pk]), f"/p/{plant.pk}")

    def test_leaf_logo_is_on_the_pages_and_the_login_screen(self):
        self.assertContains(self.client.get(reverse("admin:login")), "collection/leaf.svg")
        self.client.force_login(self.worker)
        self.assertContains(self.client.get(reverse("plant_list")), "collection/leaf.svg")

    def test_menu_marks_the_page_you_are_on(self):
        self.client.force_login(self.worker)
        plants = f'<a href="{reverse("plant_list")}" aria-current="page">Plants</a>'
        check = f'<a href="{reverse("check")}" aria-current="page">Check</a>'
        on_plants = self.client.get(reverse("plant_list"))
        self.assertContains(on_plants, plants, html=True)
        self.assertNotContains(on_plants, check, html=True)
        on_check = self.client.get(reverse("check"))
        self.assertContains(on_check, check, html=True)
        self.assertNotContains(on_check, plants, html=True)
        # A single plant's page counts as part of Plants.
        self.assertContains(self.client.get(Plant.objects.first().get_absolute_url()), plants, html=True)

    def test_bare_address_is_a_public_page_that_leads_nowhere(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Every plant named, numbered and accounted for")
        # What a search engine, or a message the address is pasted into, is told about the page:
        # what it is, its one true address, and a picture that is a picture.
        self.assertContains(response, '<meta name="description" content="Talisia keeps the records of a living plant collection')
        self.assertContains(response, '<link rel="canonical" href="https://talisia.org/">')
        self.assertContains(response, '<meta property="og:url" content="https://talisia.org/">')
        self.assertContains(response, '<meta property="og:title" content="Talisia">')
        self.assertContains(response, '<meta property="og:image" content="https://talisia.org/static/collection/talisia-princeps-card.jpg">')
        self.assertContains(response, '<meta name="twitter:card" content="summary_large_image">')
        from django.contrib.staticfiles import finders
        from PIL import Image
        with Image.open(finders.find("collection/talisia-princeps-card.jpg")) as card:
            self.assertEqual((card.size, card.format), ((1200, 630), "JPEG"))
        # Nothing is claimed that is not so, and tags that nothing reads are left out.
        for absent in ("pen source", "erbari", 'name="keywords"', 'name="robots"'):
            self.assertNotContains(response, absent)
        # What the picture shows is its caption, on the picture; the leaf is beside the name.
        self.assertContains(response, "<figcaption><em>Talisia princeps</em> Oliv.<br>Barro Colorado Island, Panama</figcaption>")
        self.assertRegex(response.content.decode(), r'<h1><img src="[^"]*leaf[^"]*\.svg" alt="">Talisia</h1>')
        # Which version this is, the day of its latest change, and whose it is.
        from datetime import date
        from collection import views
        self.assertContains(response, "Lars Rosengreen")
        # The version is what git describes: the tag, and how far the code has come since.
        with mock.patch.object(views, "version", return_value="0.1-3-g18a916a"), \
                mock.patch.object(views, "last_changed", return_value=date(2026, 12, 8)):
            # The version is a link to the code on GitHub.
            self.assertContains(
                self.client.get("/"),
                '<a href="https://github.com/lrosengreen/talisia">Version 0.1-3-g18a916a</a> · 8 December 2026<br>Lars Rosengreen',
            )
        # Where git cannot say one or the other, that part is left out and the rest still shows.
        with mock.patch.object(views, "version", return_value="0.1"), mock.patch.object(views, "last_changed", return_value=None):
            self.assertContains(self.client.get("/"), ">Version 0.1</a><br>Lars Rosengreen")
        with mock.patch.object(views, "version", return_value=""), \
                mock.patch.object(views, "last_changed", return_value=date(2026, 12, 8)):
            self.assertContains(self.client.get("/"), ">8 December 2026<br>Lars Rosengreen")
        with mock.patch.object(views, "version", return_value=""), mock.patch.object(views, "last_changed", return_value=None):
            self.assertContains(self.client.get("/"), '<p class="muted about">Lars Rosengreen</p>')

    def test_the_version_is_read_from_the_latest_version_tag(self):
        from datetime import date
        from collection import views
        said = {"describe": "v0.2-5-gabc1234", "log": "2027-01-15"}
        for cached in (views.version, views.last_changed):
            cached.cache_clear()
        try:
            with mock.patch.object(views, "_git", side_effect=lambda *words: said[words[0]]) as asked:
                self.assertEqual((views.version(), views.last_changed()), ("0.2-5-gabc1234", date(2027, 1, 15)))
                self.assertEqual((views.version(), asked.call_count), ("0.2-5-gabc1234", 2))  # asked once each
                # Only tags that are version numbers count.
                self.assertEqual(asked.call_args_list[0].args, ("describe", "--tags", "--match", "v[0-9]*"))
            for cached in (views.version, views.last_changed):
                cached.cache_clear()
            # No tag, or no git at all: nothing is said, and nothing breaks.
            with mock.patch.object(views, "_git", return_value=""):
                self.assertEqual((views.version(), views.last_changed()), ("", None))
            with mock.patch.object(views.subprocess, "run", side_effect=FileNotFoundError("git")):
                self.assertEqual(views._git("describe"), "")
        finally:
            for cached in (views.version, views.last_changed):
                cached.cache_clear()

    def test_the_front_page_leads_to_the_code_and_to_logging_in(self):
        from collection import views
        # Three links: to the public index of the plants, from the version to the code on
        # GitHub, and a small Log in.
        with mock.patch.object(views, "version", return_value="0.1"):
            response = self.client.get("/")
        self.assertContains(response, "<a ", count=3)
        self.assertContains(response, '<a href="/collection/">Browse the collection</a>')
        self.assertContains(response, '<a href="https://github.com/lrosengreen/talisia">Version 0.1</a>')
        # Log in leads to an address that asks a visitor to log in and then goes on to the
        # plant list. The plant list's own address cannot ask: it shows a visitor the public
        # index. Search engines are told not to follow the link.
        self.assertContains(response, '<a href="/collection/login/" rel="nofollow">Log in</a>')
        self.assertRedirects(self.client.get("/collection/login/"), "/collection/admin/login/?next=/collection/login/")
        # Where there is no version to show, the other two are the only links.
        with mock.patch.object(views, "version", return_value=""):
            self.assertContains(self.client.get("/"), "<a ", count=2)
        # No note to whoever reads the template shows on the page.
        self.assertNotContains(response, "{#")
        # The same page for someone who is logged in: it never redirects, and its link
        # then goes straight to the plant list.
        self.client.force_login(self.worker)
        again = self.client.get("/")
        self.assertEqual(again.status_code, 200)
        self.assertContains(again, '<a href="/collection/login/" rel="nofollow">Log in</a>')
        self.assertRedirects(self.client.get("/collection/login/"), "/collection/")
        self.assertTemplateUsed(self.client.get("/collection/"), "collection/plant_list.html")

    def test_the_name_at_the_top_leads_back_to_the_plant_list_when_logged_in(self):
        plant = Plant.objects.first()
        brand = r'<a class="brand" href="%s">'
        name = r'<div id="site-name"><a href="%s">'
        # A visitor: the public page's name leads to the front page, and so does the login page's.
        self.assertContains(self.client.get(f"/p/{plant.pk}"), brand % "/")
        self.assertContains(self.client.get(reverse("admin:login")), name % "/")
        # Logged in, it leads to the plant list from everywhere: the plant pages, the
        # public page as a visitor sees it, and Edit records.
        self.client.force_login(self.worker)
        for address in (reverse("plant_list"), plant.get_absolute_url(), f"/p/{plant.pk}?view=public"):
            self.assertContains(self.client.get(address), brand % "/collection/", msg_prefix=address)
        self.client.force_login(User.objects.create_superuser("boss", password="x"))
        for address in (reverse("admin:index"), reverse("admin:collection_source_changelist")):
            self.assertContains(self.client.get(address), brand % "/collection/", msg_prefix=address)
        # The first page of Edit records is still one step away, under Home.
        self.assertContains(self.client.get(reverse("admin:collection_source_changelist")), f'<a href="{reverse("admin:index")}">Home</a>')

    def test_edit_records_has_the_same_top_bar_as_the_plant_pages(self):
        self.client.force_login(User.objects.create_superuser("boss", password="x"))
        row = '<header class="site">'
        current = '<a class="desk" href="/collection/utilities/" aria-current="page">Utilities</a>'
        places = (
            reverse("admin:index"), reverse("admin:collection_source_changelist"),
            reverse("admin:collection_plant_change", args=[Plant.objects.first().pk]),
            reverse("admin:password_change"),
        )
        for address in places:
            page = self.client.get(address)
            self.assertContains(page, row, count=1, msg_prefix=address)
            for link in ("plant_list", "add_plant", "check", "labels", "cards", "value_report", "conservation", "todo_list"):
                self.assertContains(page, f'href="{reverse(link)}"', msg_prefix=address)
            # Edit records is reached from Utilities, so that is the page marked.
            self.assertContains(page, current, msg_prefix=address)
            self.assertContains(page, "<button>Log out</button>", msg_prefix=address)
            # Django's own line of links is gone.
            for words in ("Welcome,", "View site", 'id="user-tools"', 'id="header"'):
                self.assertNotContains(page, words, msg_prefix=address)
        # On a plant page nothing but its own page is marked, and the bar is the same one.
        listing = self.client.get(reverse("plant_list"))
        self.assertContains(listing, row, count=1)
        self.assertContains(listing, '<a class="desk" href="/collection/utilities/">Utilities</a>')
        self.assertNotContains(listing, f'href="{reverse("admin:index")}"')
        # The login page, where nobody is logged in yet, keeps the name alone.
        self.client.logout()
        login = self.client.get(reverse("admin:login"))
        self.assertContains(login, 'id="header"')
        self.assertNotContains(login, row)

    def test_the_utilities_page(self):
        address = reverse("utilities")
        self.assertEqual(address, "/collection/utilities/")
        self.assertRedirects(self.client.get(address), f"{reverse('admin:login')}?next={address}", fetch_redirect_response=False)
        self.client.force_login(self.worker)
        page = self.client.get(address)
        self.assertContains(page, '<a class="desk" href="/collection/utilities/" aria-current="page">Utilities</a>')
        self.assertContains(page, f'href="{reverse("admin:index")}"')
        self.assertContains(page, f'href="{reverse("admin:password_change")}"')
        self.assertContains(page, "You are logged in as worker.")
        # The download is of every plant: the donated iris is in it, as it is not on the list.
        self.assertContains(page, 'href="/collection/?status=all&amp;format=csv"')
        everything = self.client.get("/collection/?status=all&format=csv")
        self.assertEqual(everything["Content-Type"], "text/csv; charset=utf-8")
        text = everything.content.decode("utf-8-sig")
        self.assertIn("Sambuca", text)
        self.assertEqual(len(text.strip().splitlines()), Plant.objects.count() + 1)
        # A login with no password of its own has none to change.
        guest = User.objects.create_user("guest", is_staff=True)
        self.client.force_login(guest)
        self.assertNotContains(self.client.get(address), "Change password")

    def test_the_plant_list_offers_no_downloads(self):
        self.client.force_login(user_with("editor", "change_plant"))
        page = self.client.get(reverse("plant_list"), {"q": "welwitschia"})
        self.assertContains(page, "Clear filters")
        for words in ("Download as CSV", "Label file for these", "format=csv", "format=labels"):
            self.assertNotContains(page, words)
        # The address that used to make a label file from the list is the list again.
        asked = self.client.get(reverse("plant_list"), {"format": "labels"})
        self.assertEqual(asked["Content-Type"], "text/html; charset=utf-8")
        self.assertContains(asked, "4 plants")

    def test_login_and_editing_screens_wear_talisia_colours(self):
        page = self.client.get(reverse("admin:login"))
        self.assertContains(page, "collection/admin.css")
        # Talisia's stylesheet comes after all of Django's, so that its rules win.
        text = page.content.decode()
        self.assertGreater(text.index("collection/admin.css"), text.index("admin/css/responsive.css"))
        # Light or dark follows the device, as on the plant pages: no button to choose.
        self.assertNotContains(page, "theme.js")
        self.assertNotContains(page, "theme-toggle")
        self.client.force_login(user_with("clerk", "change_plant"))
        self.assertNotContains(self.client.get(reverse("admin:index")), "theme-toggle")

    def test_qr_address_leads_to_plant(self):
        plant = Plant.objects.first()
        self.client.force_login(self.worker)
        self.assertRedirects(self.client.get(f"/p/{plant.pk}"), plant.get_absolute_url())

    def test_qr_address_is_forgiving_about_how_it_is_written(self):
        plant = Plant.objects.first()
        self.client.force_login(self.worker)
        for written in (f"/p/{plant.pk}/", f"/p/{str(plant.pk).upper()}", f"/p/{plant.pk.hex}"):
            self.assertRedirects(self.client.get(written), plant.get_absolute_url(), msg_prefix=written)

    def test_qr_address_shows_the_public_page_to_someone_not_logged_in(self):
        plant = Plant.objects.first()
        response = self.client.get(f"/p/{plant.pk}")
        self.assertEqual(response.status_code, 200)  # not sent to the login screen
        self.assertTemplateUsed(response, "collection/public_plant.html")

    def test_a_code_that_belongs_to_no_plant_is_explained(self):
        self.client.force_login(self.worker)
        stranger = "c8944207-fccd-487d-911c-629d467f025e"
        for written in (f"/p/{stranger}", "/p/not-a-code"):
            response = self.client.get(written)
            self.assertEqual(response.status_code, 404)
            self.assertContains(response, "No plant has this code", status_code=404)
            self.assertContains(response, written[3:], status_code=404)
            self.assertContains(response, "printed from", status_code=404)

    def test_a_page_that_does_not_exist_says_so_plainly(self):
        self.client.force_login(self.worker)
        response = self.client.get("/collection/plants/c8944207-fccd-487d-911c-629d467f025e/")
        self.assertContains(response, "That page does not exist", status_code=404)
        self.assertContains(self.client.get("/collection/nothing-here/"), "That page does not exist", status_code=404)


class BackupTests(TransactionTestCase):  # the copy cannot run inside a transaction
    def test_backup_is_a_readable_copy_and_old_ones_are_pruned(self):
        Taxon.objects.create(full_name="Carica papaya")
        folder = Path(tempfile.mkdtemp())
        for stamp in ("2020-01-01-000000", "2020-01-02-000000"):
            (folder / f"talisia-{stamp}.sqlite3").touch()

        call_command("backup_database", to=str(folder), keep=2, verbosity=0)

        copies = sorted(folder.glob("talisia-*.sqlite3"))
        self.assertEqual(len(copies), 2)
        self.assertEqual(copies[0].name, "talisia-2020-01-02-000000.sqlite3")
        saved = sqlite3.connect(copies[-1])
        names = [row[0] for row in saved.execute("select full_name from collection_taxon")]
        saved.close()
        self.assertEqual(names, ["Carica papaya"])

    def test_copies_made_before_updates_are_kept_apart_from_the_nightly_ones(self):
        from collection.management.commands import backup_database
        self.assertEqual((backup_database.NIGHTLY, backup_database.BEFORE_UPDATES), (30, 10))
        folder = Path(tempfile.mkdtemp())
        # A fortnight of nightly copies, and then a busy week of updates.
        for day in range(1, 15):
            (folder / f"talisia-2020-01-{day:02d}-032000.sqlite3").touch()
        for _ in range(3):
            call_command("backup_database", to=str(folder), before_update=True, keep=2, verbosity=0)
            import time
            time.sleep(1.1)  # the copies are named to the second
        self.assertEqual(len(list(folder.glob("talisia-*.sqlite3"))), 14)  # the nightly ones, untouched
        self.assertEqual(len(list((folder / "before-updates").glob("talisia-*.sqlite3"))), 2)
        # And a nightly copy does not count the ones made before updates.
        call_command("backup_database", to=str(folder), keep=15, verbosity=0)
        self.assertEqual(len(list(folder.glob("talisia-*.sqlite3"))), 15)
        self.assertEqual(len(list((folder / "before-updates").glob("talisia-*.sqlite3"))), 2)


def user_with(name, *codenames):
    user = User.objects.create_user(name, password="x", is_staff=True)
    user.user_permissions.add(*Permission.objects.filter(codename__in=codenames))
    return user


def as_reader(plant):
    """A plant's own page as someone who may not edit plants is shown it: everything to
    read and nothing to change. Anyone who may edit is sent on from that address to Edit."""
    from django.test import Client
    reader = Client()
    reader.force_login(User.objects.filter(username="reader").first() or user_with("reader"))
    return reader.get(plant.get_absolute_url())


class CheckTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        run_import(write_csv(PERSONAL, "mac_roman"))
        cls.bench = Location.objects.create(name="Bench 1", kind="bench")
        cls.shelf = Location.objects.create(name="Shelf 2", kind="bench")
        Plant.objects.filter(legacy_number__in=["2", "663", "664"]).update(location=cls.bench)
        cls.checker = user_with("checker", "add_event")
        cls.viewer = user_with("viewer")

    def setUp(self):
        self.plant = Plant.objects.get(legacy_number="663")
        self.today = timezone.localdate()

    def test_present_is_recorded_on_plant_and_in_history(self):
        event = self.plant.record_check("present", user=self.checker, note="in flower")
        self.plant.refresh_from_db()
        self.assertEqual((self.plant.last_checked, self.plant.last_check_result), (self.today, "present"))
        self.assertEqual((event.kind, event.result, event.user, event.note), ("check", "present", self.checker, "in flower"))

    def test_not_found_leaves_the_plant_in_the_collection(self):
        self.plant.record_check("not_found")
        self.plant.refresh_from_db()
        self.assertEqual((self.plant.status, self.plant.last_check_result), ("alive", "not_found"))

    def test_wrong_location_moves_the_plant(self):
        event = self.plant.record_check("wrong_location", location=self.shelf)
        self.plant.refresh_from_db()
        self.assertEqual(self.plant.location, self.shelf)
        self.assertEqual(event.note, "Moved from Bench 1 to Shelf 2.")
        with self.assertRaises(ValueError):
            self.plant.record_check("wrong_location")
        with self.assertRaises(ValueError):
            self.plant.record_check("wrong_location", location=self.shelf)

    def test_dead_can_be_corrected_by_checking_again(self):
        self.plant.record_check("dead")
        self.plant.refresh_from_db()
        self.assertEqual(self.plant.status, "dead")
        event = self.plant.record_check("present")
        self.plant.refresh_from_db()
        self.assertEqual(self.plant.status, "alive")
        self.assertIn("found alive", event.note)

    def test_a_check_is_made_on_the_list_of_a_location_and_not_on_the_plants_page(self):
        self.client.force_login(self.checker)
        page = self.client.get(self.plant.get_absolute_url())
        self.assertNotContains(page, "Inventory check")
        self.assertNotContains(page, 'name="result"')
        url = reverse("plant_check", args=[self.plant.pk])
        walk = self.client.get(reverse("check"), {"location": self.bench.pk})
        self.assertContains(walk, f'formaction="{url}" name="result" value="present"')
        self.assertContains(walk, "tap its number and change its status or its location there")
        self.assertRedirects(self.client.post(url, {"result": "present"}), self.plant.get_absolute_url())
        self.assertEqual(Event.objects.filter(plant=self.plant, result="present").count(), 1)
        # Moving needs a place to move to; without one nothing is recorded.
        self.client.post(url, {"result": "wrong_location", "location": ""})
        self.assertEqual(Event.objects.filter(plant=self.plant).count(), 1)
        self.client.post(url, {"result": "wrong_location", "location": str(self.shelf.pk)})
        self.plant.refresh_from_db()
        self.assertEqual(self.plant.location, self.shelf)
        self.assertEqual(self.client.get(url).status_code, 405)

    def test_checking_needs_permission(self):
        self.client.force_login(self.viewer)
        self.assertNotContains(self.client.get(reverse("check"), {"location": self.bench.pk}), "formaction")
        response = self.client.post(reverse("plant_check", args=[self.plant.pk]), {"result": "dead"})
        self.assertEqual(response.status_code, 403)
        self.plant.refresh_from_db()
        self.assertEqual(self.plant.status, "alive")

    def test_return_address_must_be_on_this_site(self):
        self.client.force_login(self.checker)
        url = reverse("plant_check", args=[self.plant.pk])
        back = reverse("check") + f"?location={self.bench.pk}"
        response = self.client.post(url, {"result": "present", "next": back})
        self.assertEqual(response["Location"], f"{back}#p-{self.plant.pk}")
        response = self.client.post(url, {"result": "present", "next": "https://elsewhere.example/"})
        self.assertEqual(response["Location"], self.plant.get_absolute_url())

    def test_location_walk_shows_progress(self):
        self.client.force_login(self.checker)
        self.plant.record_check("present")
        overview = self.client.get(reverse("check"))
        self.assertContains(overview, "<strong>1 of 4</strong>")
        self.assertContains(overview, "Bench 1")
        page = self.client.get(reverse("check"), {"location": self.bench.pk})
        self.assertContains(page, "<strong>1 of 3</strong>")
        self.assertEqual(len(page.context["plants"]), 3)
        todo = self.client.get(reverse("check"), {"location": self.bench.pk, "todo": 1})
        self.assertEqual(len(todo.context["plants"]), 2)
        # Plants with no location recorded can be walked through too.
        Plant.objects.filter(legacy_number="931").update(location=None)
        self.assertContains(self.client.get(reverse("check")), "?location=none")
        unplaced = self.client.get(reverse("check"), {"location": "none"})
        self.assertEqual([p.legacy_number for p in unplaced.context["plants"]], ["931"])
        # A check made before the round started does not count.
        Plant.objects.filter(pk=self.plant.pk).update(last_checked="2020-01-01")
        self.assertContains(self.client.get(reverse("check")), "<strong>0 of 4</strong>")

    def test_list_filters_and_find(self):
        self.client.force_login(self.viewer)
        self.plant.record_check("not_found")
        self.assertContains(self.client.get(reverse("plant_list"), {"check": "not_found"}), "1 plant<")
        self.assertContains(self.client.get(reverse("plant_list"), {"check": "never"}), "3 plants")
        found = self.client.get(reverse("plant_list"), {"q": "663", "go": 1})
        self.assertRedirects(found, self.plant.get_absolute_url())
        self.assertEqual(self.client.get(reverse("plant_list"), {"q": "welwitschia", "go": 1}).status_code, 200)


@override_settings(LABEL_NAME_LENGTH=40)  # these tests are not about names too long for a label
class LabelTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        run_import(write_csv(PERSONAL, "mac_roman"))
        cls.bench = Location.objects.create(name="Bench 1", kind="bench")
        Plant.objects.filter(legacy_number__in=["663", "664"]).update(location=cls.bench)
        cls.editor = user_with("editor", "change_plant")
        cls.viewer = user_with("viewer")

    def setUp(self):
        self.client.force_login(self.editor)
        self.today = timezone.localdate()

    def rows(self, response, encoding="utf-8-sig"):
        return [line.split(",") for line in response.content.decode(encoding).splitlines()]

    def files(self):
        """The label files the Labels page offers, the newest first, each as its link names it."""
        return [int(row["made"].timestamp()) for row in self.client.get(reverse("labels")).context["exports"]]

    def download(self, file=None):
        """A label file from the Labels page: the newest, unless another is named."""
        return self.client.get(reverse("labels"), {"download": file or self.files()[0]})

    def earlier_today(self):
        """Turns the label files made so far in a test into one made earlier today, since a
        test makes its files within a second. Returns it as its link names it."""
        made = moment(self.today.year, self.today.month, self.today.day, 0, 0, 1)
        Plant.objects.filter(label_exported_on__isnull=False).update(label_exported_on=made)
        return int(made.timestamp())

    def test_export_marks_plants_and_file_has_the_agreed_columns(self):
        self.assertContains(self.client.get(reverse("labels")), "4 of 4 plants need a label")
        self.client.post(reverse("labels"), {"action": "export", "location": str(self.bench.pk)})
        self.assertEqual(Plant.objects.filter(label_exported_on__date=self.today).count(), 2)
        self.assertContains(self.client.get(reverse("labels")), "2 of 4 plants need a label")

        rows = self.rows(self.download())
        self.assertEqual(rows[0], [
            "scientific_name", "botanical_name", "cultivar", "common_name", "native_range",
            "plant_number", "qr_url", "family", "date_acquired", "source", "location", "old_number",
            "label_name",
        ])
        plant = Plant.objects.get(legacy_number="663")
        self.assertEqual(rows[1], [
            "Welwitschia mirabilis", "Welwitschia mirabilis", "", "", "Namibia",
            "2020-1/A", f"https://talisia.org/p/{plant.pk}",
            "Welwitschiaceae", "10/29/2020", "Desert Seed Co.", "Bench 1", "663",
            "Welwitschia mirabilis",
        ])
        # Every row has every column, so nothing shifts when a value is missing.
        self.assertTrue(all(len(row) == len(rows[0]) for row in rows))
        self.assertEqual(len(rows), 3)

    def test_labels_made_later_in_the_day_are_a_file_of_their_own(self):
        on_bench = set(Plant.objects.filter(location=self.bench).values_list("number", flat=True))
        self.client.post(reverse("labels"), {"action": "export", "location": str(self.bench.pk)})
        first = self.earlier_today()
        page = self.client.post(reverse("labels"), {"action": "export"}, follow=True)
        self.assertContains(page, "A new label file was made, with 2 plants.")
        self.assertNotContains(page, "today's")
        # Two files, the newest first and marked, and each holds its own plants only: merging
        # the new one prints no label of the earlier one again.
        self.assertEqual(self.files(), [label_file_of(Plant.objects.get(legacy_number="931")), first])
        self.assertContains(page, '<span class="tag">newest</span>', count=1)
        numbers = lambda file: {row[5] for row in self.rows(self.download(file))[1:]}  # noqa: E731
        newest, earlier = self.files()
        self.assertEqual(numbers(earlier), on_bench)
        self.assertEqual(len(numbers(newest)), 2)
        self.assertFalse(numbers(newest) & on_bench)
        # Undoing one leaves the other as it was.
        undone = self.client.post(reverse("labels"), {"action": "undo", "file": newest}, follow=True)
        self.assertContains(undone, "2 plants need a label again.")
        self.assertEqual(self.files(), [first])
        self.assertEqual(set(Plant.objects.filter(label_exported_on__isnull=False).values_list("number", flat=True)), on_bench)
        # A file that is not there is no file: nothing is undone, and the download is empty.
        self.client.post(reverse("labels"), {"action": "undo", "file": "yesterday"})
        self.assertEqual(self.files(), [first])
        self.assertEqual(len(self.rows(self.download(newest))), 1)

    # A plant with no date acquired yet waits for its label

    def undated(self, **marks):
        """Takes the date from the two plants on the bench, which came together."""
        on_bench = Accession.objects.filter(plants__location=self.bench)
        on_bench.update(date_acquired=None, **marks)
        return Plant.objects.filter(location=self.bench)

    def waiting(self):
        """The plants still needing a label. The donated iris never does."""
        return Plant.objects.filter(label_exported_on__isnull=True).exclude(status="donated")

    def test_a_plant_with_no_date_acquired_is_left_out_of_the_file(self):
        undated = self.undated()
        page = self.client.get(reverse("labels"))
        self.assertContains(page, "2 of them have no date acquired")
        self.assertContains(page, f'href="{reverse("plant_list")}?missing=date"')
        page = self.client.post(reverse("labels"), {"action": "export"}, follow=True)
        self.assertContains(page, "A new label file was made, with 2 plants.")
        self.assertContains(page, "2 plants were left out, because they have no date acquired.")
        self.assertEqual(set(self.waiting()), set(undated))
        # They are still on the list, and none of them is in the file.
        self.assertContains(page, "2 of 4 plants need a label")
        self.assertEqual(len(self.rows(self.download())), 3)
        # Nothing but undated plants there: no file, and the page says why, once.
        page = self.client.post(reverse("labels"), {"action": "export"}, follow=True)
        self.assertContains(page, "2 plants were left out")
        self.assertNotContains(page, "No plants there need a label.")
        # Once they have their date they go into the next file.
        Accession.objects.filter(plants__in=undated).update(date_acquired=date(2020, 10, 29))
        page = self.client.post(reverse("labels"), {"action": "export"}, follow=True)
        self.assertContains(page, "A new label file was made, with 2 plants.")
        self.assertNotContains(page, "left out")
        self.assertFalse(self.waiting().exists())

    def test_a_plant_with_no_record_of_its_date_gets_its_label(self):
        self.undated(date_unknown=True)
        page = self.client.get(reverse("labels"))
        self.assertNotContains(page, "no date acquired")
        self.assertNotContains(page, 'name="undated"')
        self.client.post(reverse("labels"), {"action": "export"})
        self.assertFalse(self.waiting().exists())

    def test_undated_plants_can_be_let_through_on_purpose(self):
        self.undated()
        self.assertContains(self.client.get(reverse("labels")), "Include the 2 with no date acquired")
        page = self.client.post(reverse("labels"), {"action": "export", "undated": "on"}, follow=True)
        self.assertFalse(self.waiting().exists())
        self.assertNotContains(page, "left out")

    def test_todays_files_and_the_last_one_before_today_are_offered_under_one_name(self):
        start = moment(self.today.year, self.today.month, self.today.day)
        # Two made today, one three days ago when only the day was recorded, and an older one.
        made = [start + timedelta(seconds=2), start + timedelta(seconds=1), start - timedelta(days=3),
                start - timedelta(days=40, hours=2)]
        for plant, when in zip(Plant.objects.order_by("number"), made):
            Plant.objects.filter(pk=plant.pk).update(label_exported_on=when)
        page = self.client.get(reverse("labels"))
        self.assertEqual([row["made"] for row in page.context["exports"]], made[:3])
        links = [f"?download={int(when.timestamp())}" for when in made]
        for link in links[:3]:
            self.assertContains(page, link)
        self.assertNotContains(page, links[3])
        # The newest is the first and is marked. A file with only a day shows no time: the
        # two times on the page are those of today's files, made just after midnight.
        self.assertContains(page, '<span class="tag">newest</span>', count=1)
        self.assertEqual([row["timed"] for row in page.context["exports"]], [True, True, False])
        self.assertContains(page, ", 12:00 a.m.", count=2)
        # The plants of the older file keep the record that their label was made.
        self.assertEqual(Plant.objects.filter(label_exported_on=made[3]).count(), 1)
        # Whichever file is downloaded, it has the name a P-touch layout is linked to.
        for when in made[:3]:
            file = self.download(int(when.timestamp()))
            self.assertEqual(len(self.rows(file)), 2)
            self.assertEqual(file["Content-Disposition"], 'attachment; filename="talisia-labels.csv"')

    def test_the_file_is_also_saved_on_the_server_where_a_folder_is_named(self):
        # Without a folder nothing is saved, and the page says nothing of it.
        self.client.post(reverse("labels"), {"action": "export", "location": str(self.bench.pk)})
        self.earlier_today()
        self.assertNotContains(self.client.get(reverse("labels")), "scp ")
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            with override_settings(LABEL_FILE_FOLDER=folder, HOSTS=["talisia.org"]):
                page = self.client.get(reverse("labels"))
                self.assertContains(page, "No label file has been saved yet.")
                self.assertContains(page, f"scp YOU@talisia.org:{folder / 'talisia-labels.csv'} .")
                # Making a file saves it, with no download needed.
                made = self.client.post(reverse("labels"), {"action": "export"}, follow=True)
                self.assertContains(made, "It is saved on the server, ready to fetch")
                saved = (folder / "talisia-labels.csv").read_bytes()
                self.assertEqual(saved, self.download().content)
                # The heading and the two plants of this file: the two made earlier are not in it.
                self.assertEqual(len(saved.decode("utf-8-sig").strip().splitlines()), 3)
                self.assertEqual(sorted(path.name for path in folder.iterdir()), ["talisia-labels.csv"])
                self.assertContains(self.client.get(reverse("labels")), "The label file asked for last was saved")
                # Downloading the earlier file replaces it: the one kept is the one asked for last.
                earlier = self.download(self.files()[1])
                self.assertEqual((folder / "talisia-labels.csv").read_bytes(), earlier.content)
                self.assertNotEqual(earlier.content, saved)  # other plants than the file before
            # A folder that is not there stops nothing, and the page says what is wrong.
            Plant.objects.update(label_exported_on=None)
            with override_settings(LABEL_FILE_FOLDER=folder / "missing"):
                made = self.client.post(reverse("labels"), {"action": "export"}, follow=True)
                self.assertContains(made, "A new label file was made, with 4 plants.")
                self.assertContains(made, "could not be saved on the server")
                self.assertEqual(self.download().status_code, 200)

    def test_everywhere_skips_plants_that_left_and_undo_restores(self):
        self.client.post(reverse("labels"), {"action": "export"})
        self.assertEqual(Plant.objects.filter(label_exported_on__date=self.today).count(), 4)
        self.assertIsNone(Plant.objects.get(status="donated").label_exported_on)
        self.client.post(reverse("labels"), {"action": "undo", "file": self.files()[0]})
        self.assertFalse(Plant.objects.filter(label_exported_on__isnull=False).exists())

    def test_doubtful_names_and_other_encodings(self):
        Plant.objects.update(status="alive")
        self.client.post(reverse("labels"), {"action": "export", "undated": "on"})
        text = self.download().content.decode("utf-8-sig")
        self.assertIn("Coryanthes bruchmuelleri (?),Coryanthes bruchmuelleri,", text)
        self.assertIn("Iris × germanica 'Sambuca',Iris × germanica,'Sambuca',bearded iris", text)

        self.client.get(reverse("labels"), {"encoding": "cp1252"})
        windows = self.download()
        self.assertIn("Iris × germanica", windows.content.decode("cp1252"))
        self.assertNotIn("Iris × germanica".encode("utf-8"), windows.content)

    def test_one_plant_can_be_put_back_on_the_list(self):
        plant = Plant.objects.get(legacy_number="663")
        Plant.objects.update(label_exported_on=timezone.now())
        self.client.post(reverse("plant_relabel", args=[plant.pk]))
        plant.refresh_from_db()
        self.assertIsNone(plant.label_exported_on)
        self.assertEqual(Plant.objects.filter(label_exported_on__isnull=True).count(), 1)

    def test_labels_need_permission(self):
        self.client.force_login(self.viewer)
        self.assertEqual(self.client.get(reverse("labels")).status_code, 403)
        self.assertEqual(self.client.post(reverse("labels"), {"action": "export"}).status_code, 403)
        self.assertFalse(Plant.objects.filter(label_exported_on__isnull=False).exists())


class LabelFileTimesMigrationTests(TransactionTestCase):
    """The update that gives a label file its time of day must leave each day's file whole."""

    def test_a_day_becomes_the_start_of_that_day_and_back(self):
        from django.db import connection
        from django.db.migrations.executor import MigrationExecutor

        before, after = [("collection", "0025_description_cards")], [("collection", "0026_label_file_times")]
        executor = MigrationExecutor(connection)
        executor.migrate(before)
        old = executor.loader.project_state(before).apps
        accession = old.get_model("collection", "Accession").objects.create(
            year=2026, serial=1, number="2026-1", taxon=old.get_model("collection", "Taxon").objects.create(full_name="Carica papaya"),
        )
        part = old.get_model("collection", "Subcollection").objects.create(name="LR", prefix="LR")
        days = [date(2026, 12, 7), date(2026, 12, 7), date(2026, 7, 4), None]  # in winter time and in summer time
        made = [
            old.get_model("collection", "Plant").objects.create(
                accession=accession, subcollection=part, suffix=at, number=f"2026-1/{letter}", label_exported_on=day,
            ).pk
            for at, (letter, day) in enumerate(zip("ABCD", days), start=1)
        ]
        try:
            MigrationExecutor(connection).migrate(after)
            now = dict(Plant.objects.values_list("pk", "label_exported_on"))
            self.assertEqual(
                [now[pk] for pk in made],
                [moment(2026, 12, 7), moment(2026, 12, 7), moment(2026, 7, 4), None],
            )
            # The two of one day are still one file, and filter as the same moment.
            self.assertEqual(Plant.objects.filter(label_exported_on=moment(2026, 12, 7)).count(), 2)
            # Back again, a moment is the day it fell on here, however late in the evening.
            Plant.objects.filter(pk=made[0]).update(label_exported_on=moment(2026, 12, 14, 23, 30))
            executor = MigrationExecutor(connection)
            executor.migrate(before)
            then = executor.loader.project_state(before).apps.get_model("collection", "Plant")
            was = dict(then.objects.values_list("pk", "label_exported_on"))
            self.assertEqual([was[pk] for pk in made], [date(2026, 12, 14), *days[1:]])
        finally:
            MigrationExecutor(connection).migrate(MigrationExecutor(connection).loader.graph.leaf_nodes())


# A few rows in the layout of Kew's names file, to stand in for the real checklist.
KEW = """plant_name_id|taxon_rank|taxon_status|family|geographic_area|taxon_name|taxon_authors|accepted_plant_name_id|powo_id
1|Genus|Accepted|Welwitschiaceae||Welwitschia|Hook.f.|1|
2|Species|Accepted|Welwitschiaceae|SW. Angola to NW. & WC. Namibia|Welwitschia mirabilis|Hook.f.|2|383591-1
3|Species|Synonym|Welwitschiaceae||Welwitschia bainesii|(Hook.f.) Carrière|2|383590-1
4|Genus|Accepted|Araceae||Monstera|Adans.|4|
5|Species|Accepted|Araceae|Mexico to Guatemala|Monstera deliciosa|Liebm.|5|87384-1
6|Genus|Accepted|Rutaceae||Citrus|L.|6|
7|Species|Artificial Hybrid|Rutaceae||Citrus × junos|Siebold ex Tanaka|7|771942-1
8|Species|Unplaced|Araceae||Monstera ignota|Auct.||
9|Species|Accepted|Sapindaceae|Panama to Venezuela and Peru|Talisia princeps|Oliv.|9|785333-1
10|Genus|Accepted|Sapindaceae||Talisia|Aubl.|10|
"""
KEW_FOLDER = tempfile.mkdtemp()
EMPTY_FOLDER = tempfile.mkdtemp()


def build_sample_checklist():
    source = Path(KEW_FOLDER) / "wcvp_names.csv"
    source.write_text(KEW, encoding="utf-8")
    checklist.build(source, "2026-12-03", target=Path(KEW_FOLDER) / "names.sqlite3")


@override_settings(DATA_DIR=KEW_FOLDER)
class ChecklistTests(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        build_sample_checklist()

    def test_accepted_name_gives_author_family_and_range(self):
        found = checklist.check("welwitschia  mirabilis")
        self.assertEqual(found.kind, "accepted")
        self.assertEqual(
            (found.match.name, found.match.authors, found.match.family, found.match.native_range),
            ("Welwitschia mirabilis", "Hook.f.", "Welwitschiaceae", "SW. Angola to NW. & WC. Namibia"),
        )
        self.assertIn("383591-1", found.match.powo_url)

    def test_synonym_points_to_the_accepted_name(self):
        found = checklist.check("Welwitschia bainesii")
        self.assertEqual((found.kind, found.accepted.name), ("synonym", "Welwitschia mirabilis"))
        self.assertEqual(found.source.native_range, "SW. Angola to NW. & WC. Namibia")

    def test_hybrid_sign_however_typed(self):
        for typed in ("Citrus x junos", "Citrus × junos", "Citrus junos"):
            self.assertEqual(checklist.check(typed).match.name, "Citrus × junos", typed)

    def test_misspellings_get_suggestions(self):
        species = checklist.check("Welwitschia mirablis")
        self.assertEqual((species.kind, [n.name for n in species.similar]), ("similar", ["Welwitschia mirabilis"]))
        genus = checklist.check("Welwitchia mirabilis")
        self.assertEqual([n.name for n in genus.similar], ["Welwitschia mirabilis"])
        # A variety Kew does not list still leads to its species.
        variety = checklist.check("Monstera deliciosa var. imaginaria")
        self.assertEqual(variety.similar[0].name, "Monstera deliciosa")

    def test_unknown_and_unplaced_names(self):
        self.assertEqual(checklist.check("Sphagnum palustre").kind, "none")
        self.assertEqual(checklist.check("Monstera ignota").kind, "unresolved")

    def test_completion_and_version(self):
        self.assertEqual(checklist.complete("welw"), ["Welwitschia mirabilis", "Welwitschia bainesii"])
        self.assertEqual(checklist.complete("we"), [])
        self.assertEqual(checklist.version(), "10 names, built 2026-12-03")

    def test_groups_from_families(self):
        self.assertEqual(group_for("Orchidaceae"), "monocot")
        self.assertEqual(group_for("Welwitschiaceae"), "gnetophyte")
        self.assertEqual(group_for("Polypodiaceae"), "fern")
        self.assertEqual(group_for("Nymphaeaceae"), "magnoliid")
        self.assertEqual(group_for("Sapindaceae", in_checklist=True), "eudicot")
        self.assertEqual(group_for("Sapindaceae"), "")
        self.assertEqual(group_for("Impatiens", in_checklist=True), "")


@override_settings(DATA_DIR=KEW_FOLDER)
class AddPlantTests(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        build_sample_checklist()

    @classmethod
    def setUpTestData(cls):
        cls.adder = user_with("adder", "add_plant")
        cls.manager = user_with("manager", "add_plant", "view_values")
        cls.viewer = user_with("viewer")
        cls.bench = Location.objects.create(name="Bench 1", kind="bench")

    def setUp(self):
        self.client.force_login(self.adder)
        self.year = timezone.localdate().year

    def entry(self, **changes):
        """The form as the page fills it in for a name, with any changes typed over it."""
        page = self.client.get(reverse("add_plant"), {"name": changes.pop("name")})
        data = {k: ("" if v is None else v) for k, v in page.context["form"].initial.items()}
        data.update(changes)
        return data

    def test_a_plant_that_is_not_added_says_so_at_the_top_and_leads_to_the_box(self):
        page = self.client.post(
            reverse("add_plant"), self.entry(name="welwitschia mirabilis", date_acquired="13/45/2020")
        )
        text = page.content.decode()
        self.assertContains(page, "<strong>Not added.</strong>")
        self.assertContains(page, '<a class="tap" href="#id_date_acquired">Date acquired</a>')
        self.assertLess(text.index("Not added."), text.index("<h1>"))
        self.assertFalse(Plant.objects.exists())
        # The box for the name asks a phone not to correct it, as the name's own boxes do.
        self.assertRegex(text, r'id="name-box"[^>]*autocorrect="off" spellcheck="false"')
        self.assertRegex(text, r'<input[^>]*name="full_name"[^>]*autocorrect="off"')
        # Nothing is said before anything has been sent.
        self.assertNotContains(self.client.get(reverse("add_plant"), {"name": "welwitschia mirabilis"}), "Not added.")

    def test_the_name_folds_to_one_line_when_the_check_has_settled_it(self):
        folded, out = '<details class="panel foldable">', '<details class="panel foldable" open>'
        page = self.client.get(reverse("add_plant"), {"name": "welwitschia mirabilis"})
        self.assertContains(page, folded)
        self.assertContains(page, "no common name")
        # Its boxes are still in the page, filled in, and are saved with the rest.
        self.assertContains(page, 'name="author" value="Hook.f."')
        self.client.post(reverse("add_plant"), self.entry(name="welwitschia mirabilis"))
        self.assertEqual(Taxon.objects.get(full_name="Welwitschia mirabilis").author, "Hook.f.")
        # Anything in doubt keeps the boxes out: a synonym, a name Kew does not know, a
        # genus with no species, and a name too long for a label, which wants a shorter one.
        for name in ("Welwitschia bainesii", "Nonesuchia imaginaria", "Welwitschia sp.",
                     "Welwitschia mirabilis 'A Cultivar With A Very Long Name'"):
            self.assertContains(self.client.get(reverse("add_plant"), {"name": name}), out, msg_prefix=name)
        # So does a blank among the boxes the check fills, here in a name recorded before.
        Taxon.objects.filter(full_name="Welwitschia mirabilis").update(common_name="tree tumbo")
        self.assertContains(self.client.get(reverse("add_plant"), {"name": "welwitschia mirabilis"}), "tree tumbo ·")
        self.assertContains(self.client.get(reverse("add_plant"), {"name": "welwitschia mirabilis"}), folded)
        # And a form sent back with a mistake in it shows everything.
        again = self.client.post(reverse("add_plant"), self.entry(name="welwitschia mirabilis", count="0"))
        self.assertContains(again, out)

    def test_name_is_checked_and_details_filled_in(self):
        page = self.client.get(reverse("add_plant"), {"name": "welwitschia mirabilis 'Big One'"})
        self.assertContains(page, "an accepted name")
        initial = page.context["form"].initial
        self.assertEqual(initial["full_name"], "Welwitschia mirabilis 'Big One'")
        self.assertEqual(
            (initial["author"], initial["family"], initial["group"], initial["native_range"]),
            ("Hook.f.", "Welwitschiaceae", "gnetophyte", "SW. Angola to NW. & WC. Namibia"),
        )
        # The date acquired is left for the person: today is rarely the day a plant arrived.
        self.assertNotIn("date_acquired", initial)

    def test_synonyms_and_misspellings_are_pointed_out(self):
        synonym = self.client.get(reverse("add_plant"), {"name": "Welwitschia bainesii"})
        self.assertContains(synonym, "is a synonym")
        self.assertContains(synonym, "?name=Welwitschia%20mirabilis")
        self.assertEqual(synonym.context["form"].initial["native_range"], "SW. Angola to NW. & WC. Namibia")
        typo = self.client.get(reverse("add_plant"), {"name": "Talisia princeps (?)"})
        self.assertEqual(typo.context["form"].initial["id_qualifier"], "?")
        typo = self.client.get(reverse("add_plant"), {"name": "Talisa princeps"})
        self.assertContains(typo, "Did you mean")
        self.assertContains(typo, "Talisia princeps")

    def test_saving_creates_every_record_needed(self):
        data = self.entry(
            name="Talisia princeps", common_name="talisia", source="Rare Fruit Co.",
            date_acquired="2025-06-01", count=3, location=str(self.bench.pk), received_as="seed",
        )
        response = self.client.post(reverse("add_plant"), data)
        plants = list(Plant.objects.all())
        self.assertRedirects(response, plants[0].get_absolute_url())
        self.assertEqual([p.number for p in plants], ["2025-1/A", "2025-1/B", "2025-1/C"])
        self.assertEqual({p.location for p in plants}, {self.bench})

        taxon = Taxon.objects.get()
        self.assertEqual(
            (taxon.full_name, taxon.botanical_name, taxon.author, taxon.common_name, taxon.native_range),
            ("Talisia princeps", "Talisia princeps", "Oliv.", "talisia", "Panama to Venezuela and Peru"),
        )
        self.assertEqual((taxon.name_status, taxon.powo_id), ("matched", "785333-1"))
        self.assertEqual((taxon.family.name, taxon.family.group), ("Sapindaceae", "eudicot"))
        accession = Accession.objects.get()
        self.assertEqual((accession.source.name, accession.received_as), ("Rare Fruit Co.", "seed"))
        self.assertContains(self.client.get(plants[0].get_absolute_url()), "Plants of the World Online")

    def test_a_job_to_do_can_be_written_as_the_plant_is_added(self):
        # Before, the plant was added first and its job written on Edit afterwards.
        page = self.client.get(reverse("add_plant"), {"name": "Talisia princeps"})
        self.assertContains(page, 'name="todo"', count=1)
        boxes = [box.name for box in page.context["form"].acquisition_fields()]
        self.assertEqual(boxes[-3:], ["description", "todo", "notes"])  # beside the notes, as on Edit
        # The box says who can read the job, when the checklist has an address for people with no login.
        self.assertNotContains(page, "People without a login")
        with override_settings(TODO_LINK="a-secret-for-the-tests"):
            page = self.client.get(reverse("add_plant"), {"name": "Talisia princeps"})
            self.assertContains(page, "People without a login can read this on the checklist.")
        # It is kept as one line, on every plant added with it, and is still to be done.
        self.client.post(reverse("add_plant"), self.entry(
            name="Talisia princeps", count=2, location=str(self.bench.pk), todo="  repot,  and\tstake ",
        ))
        self.assertEqual(
            list(Plant.objects.values_list("number", "todo", "todo_done")),
            [(f"{self.year}-1/A", "repot, and stake", None), (f"{self.year}-1/B", "repot, and stake", None)],
        )
        self.client.force_login(user_with("worker", "change_plant"))
        listed = self.client.get(reverse("todo_list")).context["groups"]
        self.assertEqual(
            [(group["place"], [plant.todo for plant in group["plants"]]) for group in listed],
            [("Bench 1", ["repot, and stake"] * 2)],
        )
        # Left empty, the plant has no job. One too long is not cut short without a word.
        self.client.force_login(self.adder)
        self.client.post(reverse("add_plant"), self.entry(name="welwitschia mirabilis"))
        self.assertEqual(Plant.objects.get(accession__taxon__full_name="Welwitschia mirabilis").todo, "")
        page = self.client.post(reverse("add_plant"), self.entry(name="Monstera deliciosa", todo="x" * 501))
        self.assertContains(page, '<a class="tap" href="#id_todo">To do</a>')
        self.assertEqual(Plant.objects.count(), 3)

    def test_the_date_acquired_is_typed_as_on_the_labels(self):
        # A typed box and not the browser's calendar, which on a phone makes an old date
        # hard to reach and fills in today's date at a touch.
        from datetime import date
        from django.core.exceptions import ValidationError
        from .forms import TypedDateField
        page = self.client.get(reverse("add_plant"), {"name": "Talisia princeps"})
        box = str(page.context["form"]["date_acquired"])
        self.assertIn('placeholder="MM/DD/YYYY"', box)
        self.assertNotIn('type="date"', box)

        field = TypedDateField()
        # Month/day/year; eight bare digits, in case the page did not put the slashes in;
        # and year first, as dates were sent before.
        for typed in ("10/29/2020", " 10/29/2020 ", "10292020", "2020-10-29"):
            self.assertEqual(field.clean(typed), date(2020, 10, 29), typed)
        self.assertEqual(field.clean("1/5/2020"), date(2020, 1, 5))
        self.assertIsNone(field.clean(""))
        for wrong in ("10/29/20", "1052020", "13/01/2020", "02/30/2021", "last spring"):
            with self.subTest(wrong), self.assertRaisesMessage(ValidationError, "for example 10/29/2020"):
                field.clean(wrong)

        self.client.post(reverse("add_plant"), self.entry(name="Talisia princeps", date_acquired="06/01/2019"))
        accession = Accession.objects.get()
        self.assertEqual((accession.date_acquired, accession.year), (date(2019, 6, 1), 2019))
        # A date already saved is shown the same way, as on the Edit page.
        self.assertEqual(field.widget.format_value(accession.date_acquired), "06/01/2019")

    def test_a_known_name_and_source_are_reused_and_edits_apply(self):
        self.client.post(reverse("add_plant"), self.entry(name="Talisia princeps", source="Rare Fruit Co."))
        page = self.client.get(reverse("add_plant"), {"name": "talisia princeps"})
        self.assertContains(page, "is already in Talisia, on 1 plant")
        self.client.post(reverse("add_plant"), self.entry(
            name="talisia princeps", source="rare fruit co.", common_name="pitomba", date_acquired="", legacy_number="2"))
        self.assertEqual((Taxon.objects.count(), Family.objects.count(), Source.objects.count()), (1, 1, 1))
        self.assertEqual(Taxon.objects.get().common_name, "pitomba")
        self.assertEqual(
            sorted(Plant.objects.values_list("number", flat=True)), [f"{self.year}-1/A", f"{self.year}-2/A"])
        self.assertIsNone(Accession.objects.get(serial=2).date_acquired)

    def test_a_plant_that_may_be_here_already_is_asked_about_once(self):
        add = reverse("add_plant")
        data = self.entry(name="Talisia princeps", source="Rare Fruit Co.", date_acquired="06/06/2022", location=str(self.bench.pk))
        self.client.post(add, data)
        first = Plant.objects.get()
        # The plants of a name are shown as soon as the name is checked.
        page = self.client.get(add, {"name": "Talisia princeps"})
        self.assertContains(page, f'<a href="{first.get_absolute_url()}">{first.number}</a> · acquired June 6, 2022 · Rare Fruit Co. · Bench 1')
        # The same again, as from a button pressed twice: nothing is saved, and the first is shown.
        page = self.client.post(add, data)
        self.assertEqual((Plant.objects.count(), page.context["same"]), (1, [first]))
        self.assertContains(page, "Not added: this plant may already be in Talisia.")
        self.assertContains(page, "Add it as another plant")
        self.assertContains(page, 'value="06/06/2022"')  # what was typed is still there
        # Saving again is the answer, for the plants that were asked about.
        asked = {**data, "asked": f"{first.pk} "}
        self.assertContains(self.client.post(add, asked, follow=True), "Added 2022-2/A")
        self.assertEqual(self.client.post(add, asked).status_code, 200)  # now there is another to ask about
        self.assertEqual(Plant.objects.count(), 2)

    def test_what_makes_a_plant_probably_one_that_is_here(self):
        from .forms import probably_here
        taxon = Taxon.objects.create(full_name="Inga vera")

        def plant(old="", acquired=None, days_ago=10):
            made = Plant.objects.create(accession=Accession.objects.create(taxon=taxon, date_acquired=acquired), legacy_number=old)
            Plant.objects.filter(pk=made.pk).update(created=timezone.now() - timedelta(days=days_ago))
            return made

        dated, numbered = plant(acquired=date(2022, 6, 6)), plant(old="LR 453")
        self.assertEqual(probably_here("inga vera", date(2022, 6, 6), [""]), [dated])
        self.assertEqual(probably_here("Inga vera", None, ["", "lr453"]), [numbered])
        # Bought again another day, or of another name, it is another plant.
        self.assertEqual(probably_here("Inga vera", date(2023, 6, 6), ["700"]), [])
        self.assertEqual(probably_here("Inga edulis", date(2022, 6, 6), ["LR453"]), [])
        # With nothing to tell two apart, only one added within the day counts.
        plant()
        self.assertEqual(probably_here("Inga vera", None, [""]), [])
        recent = plant(days_ago=0)
        self.assertEqual(probably_here("Inga vera", None, [""]), [recent])
        self.assertEqual(probably_here("Inga vera", None, ["700"]), [])

    def test_gaps_in_an_imported_name_are_filled_from_kew(self):
        family = Family.objects.create(name="Welwitschiaceae", group="gnetophyte")
        Taxon.objects.create(full_name="Welwitschia mirabilis", botanical_name="Welwitschia mirabilis",
                             family=family, native_range="Namib Desert")
        page = self.client.get(reverse("add_plant"), {"name": "Welwitschia mirabilis"})
        initial = page.context["form"].initial
        # The collection's own wording is kept; only the missing author is added.
        self.assertEqual((initial["native_range"], initial["author"]), ("Namib Desert", "Hook.f."))
        self.client.post(reverse("add_plant"), self.entry(name="Welwitschia mirabilis"))
        taxon = Taxon.objects.get()
        self.assertEqual((taxon.author, taxon.native_range, taxon.powo_id, taxon.name_status),
                         ("Hook.f.", "Namib Desert", "383591-1", "matched"))

    def test_suggestions_can_be_overridden_and_cultivars_split(self):
        self.client.post(reverse("add_plant"), self.entry(
            name="Monstera deliciosa 'Thai Constellation'", family="Araceae", group="monocot",
            native_range="garden origin", author=""))
        taxon = Taxon.objects.get()
        self.assertEqual((taxon.botanical_name, taxon.cultivar), ("Monstera deliciosa", "'Thai Constellation'"))
        self.assertEqual((taxon.native_range, taxon.author), ("garden origin", ""))

    def test_names_kew_does_not_know_are_entered_by_hand(self):
        page = self.client.get(reverse("add_plant"), {"name": "Sphagnum palustre"})
        self.assertContains(page, "is not in the Kew checklist")
        self.client.post(reverse("add_plant"), self.entry(
            name="Sphagnum palustre", family="sphagnaceae", group="bryophyte"))
        taxon = Taxon.objects.get()
        self.assertEqual((taxon.name_status, taxon.family.name, taxon.family.group),
                         ("unmatched", "Sphagnaceae", "bryophyte"))
        # A group needs a family to belong to.
        bad = self.client.post(reverse("add_plant"), self.entry(name="Sphagnum fuscum", group="bryophyte"))
        self.assertContains(bad, "Give the family")
        self.assertEqual(Taxon.objects.count(), 1)

    def test_values_only_for_those_allowed_to_see_them(self):
        self.assertNotContains(self.client.get(reverse("add_plant"), {"name": "Talisia princeps"}), "Value of each")
        self.client.post(reverse("add_plant"), self.entry(name="Talisia princeps", value="45.00"))
        self.assertIsNone(Plant.objects.get().value)
        self.client.force_login(self.manager)
        self.client.post(reverse("add_plant"), self.entry(
            name="Talisia princeps", value="45.00", value_basis="purchase", count=2, legacy_number="2, 3"))
        self.assertEqual(Plant.objects.filter(value=Decimal("45.00"), value_basis="purchase").count(), 2)

    def test_divisions_join_the_parents_accession(self):
        self.client.post(reverse("add_plant"), self.entry(name="Talisia princeps", location=str(self.bench.pk)))
        parent = Plant.objects.get()
        page = self.client.get(reverse("add_to_accession", args=[parent.pk]))
        self.assertEqual(page.context["form"].initial["location"], self.bench.pk)
        self.client.post(reverse("add_to_accession", args=[parent.pk]), {
            "count": 2, "origin": "propagated", "location": "", "notes": "rooted in water",
        })
        new = Plant.objects.exclude(pk=parent.pk)
        self.assertEqual([p.number for p in new], [f"{self.year}-1/B", f"{self.year}-1/C"])
        self.assertEqual({p.propagated_from for p in new}, {parent})
        self.assertEqual(Accession.objects.count(), 1)

    def test_typing_suggestions_and_permissions(self):
        names = self.client.get(reverse("name_suggestions"), {"q": "talis"}).json()["names"]
        self.assertEqual(names, ["Talisia princeps"])
        self.client.force_login(self.viewer)
        self.assertEqual(self.client.get(reverse("add_plant")).status_code, 403)
        self.assertEqual(self.client.post(reverse("add_plant"), {"full_name": "Talisia princeps", "count": 1}).status_code, 403)
        self.assertNotContains(self.client.get(reverse("plant_list")), "Add plant")

    @override_settings(DATA_DIR=EMPTY_FOLDER)
    def test_works_without_the_checklist(self):
        self.assertContains(self.client.get(reverse("add_plant")), "Name checking is not set up")
        self.client.post(reverse("add_plant"), self.entry(name="Talisia princeps", family="Sapindaceae"))
        self.assertEqual(Taxon.objects.get().name_status, "unchecked")
        self.assertEqual(Plant.objects.count(), 1)


def photo_file(size=(3000, 2000), name="label.png"):
    from PIL import Image
    data = io.BytesIO()
    Image.new("RGB", size, (240, 240, 230)).save(data, "PNG")
    return SimpleUploadedFile(name, data.getvalue(), content_type="image/png")


def reply(declined=False, **fields):
    """A stand-in for what ai.py's call to the service returns, a reading and the whole
    response: no test here calls the real service."""
    blank = dict.fromkeys(label_reader.LabelReading.model_fields, "")
    reading = None if declined else label_reader.LabelReading(**{**blank, **fields})
    return reading, SimpleNamespace(model="test-model", usage=SimpleNamespace(input_tokens=1, output_tokens=1))


@override_settings(DATA_DIR=KEW_FOLDER)
class LabelReaderTests(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        build_sample_checklist()

    @classmethod
    def setUpTestData(cls):
        cls.adder = user_with("adder", "add_plant")
        cls.manager = user_with("manager", "add_plant", "view_values")
        cls.viewer = user_with("viewer")

    def setUp(self):
        self.client.force_login(self.adder)
        # A key that is not real, and a guarantee that the real service is never called.
        env = mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "test-key-not-real"})
        self.ask = mock.Mock(return_value=reply())
        mock.patch.dict(ai._ASK, {("anthropic", "read"): self.ask, ("openai", "read"): self.ask}).start()
        env.start()
        self.addCleanup(mock.patch.stopall)

    def read(self, **fields):
        self.ask.return_value = reply(**fields)
        return self.client.post(reverse("read_label"), {"photo": photo_file()})

    def test_photo_is_shrunk_and_sent_as_jpeg(self):
        from PIL import Image
        self.read(scientific_name="Talisia princeps")
        sent = Image.open(io.BytesIO(self.ask.call_args.args[4]))
        self.assertEqual((sent.format, max(sent.size)), ("JPEG", label_reader.LONGEST_SIDE))

    def test_price_and_date_are_only_used_when_sensible(self):
        reading = reply(price="$1,014.95", date="2024-03-14")[0]
        self.assertEqual((reading.value, reading.acquired.isoformat()), (Decimal("1014.95"), "2024-03-14"))
        odd = reply(price="call for price", date="spring 2024")[0]
        self.assertEqual((odd.value, odd.acquired), (None, None))
        self.assertIsNone(reply(date="2999-01-01")[0].acquired)

    def test_reading_fills_the_form_and_the_name_is_still_checked(self):
        response = self.read(
            scientific_name="talisia princeps", common_name="pitomba", source="Rare Fruit Co.",
            price="45.00", date="2024-03-14", number="#1187", other_text="full sun",
        )
        self.assertRedirects(response, reverse("add_plant") + "?name=Talisia+princeps&label=1")
        page = self.client.get(response["Location"])
        self.assertContains(page, "Read from the label")
        self.assertContains(page, "The label also says: full sun")
        self.assertContains(page, "an accepted name")
        initial = page.context["form"].initial
        self.assertEqual(
            (initial["author"], initial["family"], initial["common_name"], initial["source"], initial["legacy_number"]),
            ("Oliv.", "Sapindaceae", "pitomba", "Rare Fruit Co.", "#1187"),
        )
        self.assertEqual(initial["date_acquired"].isoformat(), "2024-03-14")
        self.assertNotIn("value", initial)  # this user may not see values
        # Reloading the page does not read the photo again.
        self.client.get(response["Location"])
        self.assertEqual(self.ask.call_count, 1)

    def test_price_becomes_the_value_for_managers_and_the_reading_is_dropped_after_saving(self):
        self.client.force_login(self.manager)
        response = self.read(scientific_name="Talisia princeps", price="45.00")
        page = self.client.get(response["Location"])
        initial = page.context["form"].initial
        self.assertEqual((initial["value"], initial["value_basis"]), (Decimal("45.00"), "purchase"))
        data = {k: ("" if v is None else v) for k, v in initial.items()}
        self.client.post(reverse("add_plant"), data)
        self.assertEqual(Plant.objects.get().value, Decimal("45.00"))
        self.assertNotIn("label_reading", self.client.session)

    def test_a_reading_follows_a_corrected_name_but_not_a_name_typed_later(self):
        response = self.read(scientific_name="Talisa princeps", source="Rare Fruit Co.")
        page = self.client.get(response["Location"])
        self.assertContains(page, "Did you mean")
        self.assertContains(page, "?name=Talisia%20princeps&amp;label=1")
        corrected = self.client.get(reverse("add_plant"), {"name": "Talisia princeps", "label": 1})
        self.assertEqual(corrected.context["form"].initial["source"], "Rare Fruit Co.")
        self.assertEqual(self.ask.call_count, 1)
        # A name typed by hand afterwards starts clean.
        typed = self.client.get(reverse("add_plant"), {"name": "Monstera deliciosa"})
        self.assertNotContains(typed, "Read from the label")
        self.assertNotIn("source", typed.context["form"].initial)

    def test_family_and_range_from_the_label_fill_gaps_only(self):
        # Kew knows this name, so its family and range stand and the label's are not used.
        known = self.read(scientific_name="Talisia princeps", family="Moraceae", native_range="Mexico")
        initial = self.client.get(known["Location"]).context["form"].initial
        self.assertEqual((initial["family"], initial["native_range"]), ("Sapindaceae", "Panama to Venezuela and Peru"))
        # Kew does not know this one, so the label is all there is.
        unknown = self.read(scientific_name="Sphagnum palustre", family="sphagnaceae", native_range="Northern Hemisphere")
        initial = self.client.get(unknown["Location"]).context["form"].initial
        self.assertEqual(
            (initial["family"], initial["group"], initial["native_range"]),
            ("Sphagnaceae", "bryophyte", "Northern Hemisphere"),
        )

    def test_old_number_is_kept_and_an_existing_plant_is_pointed_out(self):
        taxon = Taxon.objects.create(full_name="Talisia princeps", botanical_name="Talisia princeps")
        existing = Plant.objects.create(
            accession=Accession.objects.create(year=2020, taxon=taxon), legacy_number="663")
        response = self.read(scientific_name="Talisia princeps", number="LR663")
        page = self.client.get(response["Location"])
        self.assertContains(page, "This plant may already be in Talisia")
        self.assertContains(page, existing.get_absolute_url())
        # Added anyway, with a different number: the old number is stored on the plant.
        fresh = self.read(scientific_name="Talisia princeps", number="LR700")
        page = self.client.get(fresh["Location"])
        self.assertNotContains(page, "This plant may already be in Talisia")
        data = {k: ("" if v is None else v) for k, v in page.context["form"].initial.items()}
        self.client.post(reverse("add_plant"), {**data, "count": 2})
        added = Plant.objects.exclude(pk=existing.pk).order_by("suffix")
        self.assertEqual([p.legacy_number for p in added], ["LR700", ""])
        self.assertContains(self.client.get(reverse("plant_list"), {"q": "LR700"}), "1 plant<")

    def test_no_name_on_the_label(self):
        response = self.read(other_text="2x4 lumber")
        self.assertRedirects(response, reverse("add_plant"), fetch_redirect_response=False)
        page = self.client.get(reverse("add_plant"))
        self.assertContains(page, "No scientific name could be read from that photo. It says: 2x4 lumber.")

    def test_failures_are_explained_without_details(self):
        import anthropic
        import httpx2
        request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
        for problem, words in [
            (anthropic.APITimeoutError(request=request), "took too long"),
            (anthropic.APIConnectionError(request=request), "could not be reached"),
        ]:
            self.ask.side_effect = problem
            self.client.post(reverse("read_label"), {"photo": photo_file()})
            self.assertContains(self.client.get(reverse("add_plant")), words)
        self.ask.side_effect = None
        self.ask.return_value = reply(declined=True)
        self.client.post(reverse("read_label"), {"photo": photo_file()})
        self.assertContains(self.client.get(reverse("add_plant")), "could not be read from that photo")

    def test_another_service_can_be_chosen(self):
        page = self.client.get(reverse("add_plant"))
        self.assertContains(page, "The photo is sent to Anthropic&#x27;s Claude to be read.")
        with override_settings(AI_SERVICE="openai"):
            # Claude's key is no use to it, so nothing is offered until it has its own.
            self.assertNotContains(self.client.get(reverse("add_plant")), "Or photograph the label")
            with mock.patch.dict(os.environ, {"OPENAI_API_KEY": "test-key-not-real"}):
                page = self.client.get(reverse("add_plant"))
                self.assertContains(page, "The photo is sent to OpenAI&#x27;s GPT to be read.")
                self.assertEqual(ai.key_name(), "OPENAI_API_KEY")

    @skipUnless(importlib.util.find_spec("openai"), "the openai package is installed only where it is used")
    def test_the_other_service_reads_a_label_and_its_failures_are_explained(self):
        import httpx2
        import openai
        request = httpx2.Request("POST", "https://api.openai.com/v1/responses")
        with override_settings(AI_SERVICE="openai"), mock.patch.dict(os.environ, {"OPENAI_API_KEY": "test-key-not-real"}):
            response = self.read(scientific_name="Talisia princeps")
            self.assertRedirects(response, reverse("add_plant") + "?name=Talisia+princeps&label=1", fetch_redirect_response=False)
            self.assertIs(self.ask.call_args.args[0], openai)
            self.assertEqual(self.ask.call_args.args[1], ai.SERVICES["openai"]["model"])
            for problem, words in [
                (openai.APITimeoutError(request=request), "took too long"),
                (openai.RateLimitError("no credit", response=httpx2.Response(429, request=request), body=None), "is busy"),
                (openai.AuthenticationError("bad key", response=httpx2.Response(401, request=request), body=None), "API key was not accepted"),
            ]:
                self.ask.side_effect = problem
                self.client.post(reverse("read_label"), {"photo": photo_file()})
                self.assertContains(self.client.get(reverse("add_plant")), words)

    def test_what_is_sent_to_the_other_service(self):
        """The call itself, with a stand-in for OpenAI's client that keeps what it is given."""
        sent = {}

        def parse(**details):
            sent.update(details)
            return SimpleNamespace(status=sent.pop("status", "completed"), output_parsed="the answer")

        client = SimpleNamespace(OpenAI=lambda **options: SimpleNamespace(responses=SimpleNamespace(parse=parse)))
        found, _ = ai._openai_read(client, "a-model", "Instructions.", "Read this.", b"jpeg", label_reader.LabelReading)
        self.assertEqual(found, "the answer")
        self.assertEqual((sent["model"], sent["instructions"], sent["text_format"]), ("a-model", "Instructions.", label_reader.LabelReading))
        picture, words = sent["input"][0]["content"]
        self.assertEqual(picture, {"type": "input_image", "image_url": "data:image/jpeg;base64,anBlZw=="})
        self.assertEqual(words, {"type": "input_text", "text": "Read this."})

        found, _ = ai._openai_search(client, "a-model", "Instructions.", "What of Talisia?", conservation.Finding, 5)
        self.assertEqual(found, "the answer")
        self.assertEqual((sent["input"], sent["tools"], sent["max_tool_calls"]), ("What of Talisia?", [{"type": "web_search"}], 5))
        sent["status"] = "incomplete"  # cut short: whatever came back is not an answer
        self.assertIsNone(ai._openai_search(client, "a-model", "Instructions.", "What of Talisia?", conservation.Finding, 5)[0])

    def test_bad_uploads(self):
        self.client.post(reverse("read_label"), {})
        self.assertContains(self.client.get(reverse("add_plant")), "Take or choose a photo")
        notes = SimpleUploadedFile("notes.txt", b"not a picture", content_type="text/plain")
        self.client.post(reverse("read_label"), {"photo": notes})
        self.assertContains(self.client.get(reverse("add_plant")), "could not be opened as a photo")
        self.assertFalse(self.ask.called)

    def test_not_offered_without_a_key_and_needs_permission(self):
        self.assertContains(self.client.get(reverse("add_plant")), "Or photograph the label")
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": ""}):
            self.assertNotContains(self.client.get(reverse("add_plant")), "Or photograph the label")
            self.client.post(reverse("read_label"), {"photo": photo_file()})
            self.assertContains(self.client.get(reverse("add_plant")), "not set up on this computer")
        self.assertFalse(self.ask.called)
        self.client.force_login(self.viewer)
        self.assertEqual(self.client.post(reverse("read_label"), {"photo": photo_file()}).status_code, 403)
        self.assertEqual(self.client.get(reverse("read_label")).status_code, 403)


class LoginProtectionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user("gardener", password="the-right-password", is_staff=True)

    def attempt(self, password, username="gardener", **extra):
        return self.client.post(
            reverse("admin:login"), {"username": username, "password": password, "next": "/collection/"}, **extra
        )

    def logged_in(self):
        return "_auth_user_id" in self.client.session

    def test_after_five_wrong_passwords_even_the_right_one_is_refused(self):
        for _ in range(5):
            self.assertContains(self.attempt("a guess"), "Please enter the correct")
        self.assertEqual(LoginFailure.objects.count(), 5)
        response = self.attempt("the-right-password")
        self.assertContains(response, "Too many wrong passwords. Wait 15 minutes and try again.")
        self.assertFalse(self.logged_in())
        # Tries made during the wait are not counted, so the wait does not keep growing.
        self.attempt("another guess")
        self.assertEqual(LoginFailure.objects.count(), 5)

    def test_the_wait_ends_and_a_good_login_clears_the_count(self):
        for _ in range(5):
            self.attempt("a guess")
        LoginFailure.objects.update(at=timezone.now() - timedelta(minutes=16))
        self.assertEqual(self.attempt("the-right-password").status_code, 302)
        self.assertTrue(self.logged_in())
        self.assertFalse(LoginFailure.objects.exists())

    def test_a_few_mistakes_do_no_harm(self):
        for _ in range(4):
            self.attempt("a typo")
        self.assertEqual(self.attempt("the-right-password").status_code, 302)
        self.assertTrue(self.logged_in())

    def test_capitals_in_the_login_name_do_not_reset_the_count(self):
        for name in ("gardener", "Gardener", "GARDENER", " gardener", "gardener"):
            self.attempt("a guess", username=name)
        self.assertContains(self.attempt("the-right-password"), "Too many wrong passwords")

    def test_one_address_trying_many_names_is_stopped(self):
        for number in range(20):
            self.attempt("a guess", username=f"name{number}")
        self.assertContains(self.attempt("the-right-password"), "Too many wrong passwords")
        # Someone at another address is not affected.
        self.assertEqual(self.attempt("the-right-password", REMOTE_ADDR="203.0.113.9").status_code, 302)

    def test_the_wait_shown_is_what_is_left(self):
        for _ in range(5):
            self.attempt("a guess")
        LoginFailure.objects.update(at=timezone.now() - timedelta(minutes=14, seconds=30))
        self.assertContains(self.attempt("the-right-password"), "Wait 1 minute and try again.")

    def test_address_comes_from_the_web_server_in_front(self):
        request = RequestFactory().get(
            "/", REMOTE_ADDR="127.0.0.1", HTTP_X_FORWARDED_FOR="10.9.9.9, 198.51.100.7"
        )
        # A development copy has nothing in front of it, so the header proves nothing.
        self.assertEqual(logins.address_of(request), "127.0.0.1")
        with override_settings(HOSTS=["talisia.org"]):
            # The last address is the one the web server added; earlier ones can be made up.
            self.assertEqual(logins.address_of(request), "198.51.100.7")

    def test_old_entries_are_cleared_out(self):
        LoginFailure.objects.create(username="someone", at=timezone.now() - timedelta(days=31))
        self.attempt("a guess")
        self.assertEqual(list(LoginFailure.objects.values_list("username", flat=True)), ["gardener"])


def camera_photo(size=(4000, 3000), taken="2021:06:15 10:30:00", turned=False, name="IMG_0001.jpg"):
    """A JPEG as a phone camera would write it, with the date and how the phone was held."""
    from PIL import Image
    image = Image.new("RGB", size, (60, 140, 80))
    exif = Image.Exif()
    if taken:
        exif[0x0132] = taken
        exif.get_ifd(0x8769)[0x9003] = taken
    if turned:
        exif[0x0112] = 6  # held upright: the picture needs a quarter turn
    exif[0x8825] = {1: "N", 2: (37.0, 20.0, 0.0)}  # where it was taken
    data = io.BytesIO()
    image.save(data, "JPEG", exif=exif)
    return SimpleUploadedFile(name, data.getvalue(), content_type="image/jpeg")


class PhotoTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        taxon = Taxon.objects.create(full_name="Talisia princeps", botanical_name="Talisia princeps")
        cls.plant = Plant.objects.create(accession=Accession.objects.create(year=2024, taxon=taxon))
        cls.worker = user_with("worker", "add_photo", "change_photo")
        cls.manager = user_with("manager", "add_photo", "change_photo", "delete_photo")
        cls.viewer = user_with("viewer")

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        settings = override_settings(MEDIA_ROOT=self.folder)
        settings.enable()
        self.addCleanup(settings.disable)
        self.client.force_login(self.worker)

    def send(self, *files, **more):
        return self.client.post(reverse("add_photos", args=[self.plant.pk]), {"photos": list(files), **more})

    def files(self):
        return sorted(path.name for path in self.folder.rglob("*.jpg"))

    def test_photos_are_added_on_the_edit_page_which_comes_back_as_it_was(self):
        self.client.force_login(user_with("editor", "change_plant", "add_photo"))
        edit = reverse("edit_plant", args=[self.plant.pk]) + "?next=/collection/%3Fmissing%3Dphoto"
        page = self.client.get(edit)
        self.assertContains(page, "Add photos")
        self.assertContains(page, f'action="{reverse("add_photos", args=[self.plant.pk])}"')
        self.assertContains(page, f'<input type="hidden" name="next" value="{edit}">', html=True)
        # The button and the pictures come before the boxes.
        text = page.content.decode()
        self.assertLess(text.index('id="photos"'), text.index('id="edit-form"'))
        # Sent from there, the page comes back at its photos with its way back to the list.
        response = self.send(camera_photo(), next=edit)
        self.assertRedirects(response, edit + "#photos", fetch_redirect_response=False)
        photo = Photo.objects.get()
        page = self.client.get(edit)
        self.assertContains(page, photo.get_absolute_url())
        self.assertContains(page, "Save and go back to the list")
        # The photo's own page leads back to the plant's address, which is Edit for this person.
        own = self.client.get(photo.get_absolute_url())
        self.assertContains(own, f'href="{self.plant.get_absolute_url()}#photos"')
        self.assertRedirects(self.client.get(self.plant.get_absolute_url()), reverse("edit_plant", args=[self.plant.pk]))
        # An address somewhere else is not followed.
        response = self.send(camera_photo(), next="https://elsewhere.example/")
        self.assertRedirects(response, self.plant.get_absolute_url() + "#photos", fetch_redirect_response=False)

    def test_the_boxes_are_marked_while_they_hold_something_not_saved(self):
        # Adding photos loads the page afresh, so the page asks first when the boxes hold
        # something not saved. A mistake sent back is such a thing; the page as it arrives is not.
        self.client.force_login(user_with("editor", "change_plant", "add_photo"))
        edit = reverse("edit_plant", args=[self.plant.pk])
        self.assertContains(self.client.get(edit), '<form method="post" id="edit-form">')
        self.assertContains(self.client.post(edit, {"status": "no such status"}), '<form method="post" id="edit-form" data-unsaved>')

    def test_a_photo_is_reduced_turned_upright_and_dated(self):
        from PIL import Image
        response = self.send(camera_photo(turned=True))
        self.assertRedirects(response, self.plant.get_absolute_url() + "#photos", fetch_redirect_response=False)
        photo = Photo.objects.get()
        self.assertEqual(photo.plant, self.plant)
        self.assertEqual(photo.added_by, self.worker)
        self.assertEqual(str(photo.date), "2021-06-15")           # from the camera
        self.assertEqual((photo.width, photo.height), (1500, 2000))  # turned, and no side over 2000
        self.assertEqual(self.files(), [f"{photo.pk}-small.jpg", f"{photo.pk}.jpg"])
        self.assertTrue((self.folder / "plants" / str(self.plant.pk) / f"{photo.pk}.jpg").exists())
        with Image.open(photo.small.path) as small:
            self.assertEqual(small.size, (360, 480))
        # Nothing the camera wrote is kept, in particular not where the picture was taken.
        with Image.open(photo.image.path) as saved:
            self.assertEqual(dict(saved.getexif()), {})

    def test_the_date_falls_back_to_the_browsers_and_then_to_today(self):
        self.send(camera_photo(taken=None), taken="2019-03-02")
        self.send(camera_photo(taken=None))
        self.send(camera_photo(taken=None), taken="2999-01-01")  # nonsense is ignored
        self.send(camera_photo(taken=None), taken="not a date")
        today = timezone.localdate()
        self.assertEqual(
            sorted(Photo.objects.values_list("date", flat=True)),
            sorted([today.replace(2019, 3, 2), today, today, today]),
        )

    def test_several_at_once(self):
        response = self.send(camera_photo(name="a.jpg"), camera_photo(name="b.jpg"), photo_file())
        self.assertEqual(Photo.objects.count(), 3)
        self.assertContains(self.client.get(response["Location"]), "3 photos added.")

    def test_what_cannot_be_used_is_reported(self):
        notes = SimpleUploadedFile("notes.txt", b"not a picture", content_type="text/plain")
        page = self.client.get(self.send(notes, camera_photo())["Location"])
        self.assertContains(page, "Photo added.")
        self.assertContains(page, "could not be opened as a picture")
        self.assertEqual(Photo.objects.count(), 1)
        self.assertContains(self.client.get(self.send()["Location"]), "No picture was chosen.")

    def test_photos_show_on_the_plant_page_and_have_a_page_of_their_own(self):
        self.send(camera_photo())
        photo = Photo.objects.get()
        page = self.client.get(self.plant.get_absolute_url())
        self.assertContains(page, reverse("photo_file", args=[photo.pk, "small"]))
        self.assertContains(page, photo.get_absolute_url())
        self.assertContains(page, "Add photos")
        own = self.client.get(photo.get_absolute_url())
        self.assertContains(own, reverse("photo_file", args=[photo.pk, "full"]))
        self.assertContains(own, "Talisia princeps")
        self.assertNotContains(own, "Delete this photo")  # workers add; only managers delete
        for size in ("small", "full"):
            picture = self.client.get(reverse("photo_file", args=[photo.pk, size]))
            self.assertEqual(picture["Content-Type"], "image/jpeg")
            self.assertTrue(b"".join(picture.streaming_content).startswith(b"\xff\xd8"))
        self.assertEqual(self.client.get(reverse("photo_file", args=[photo.pk, "other"])).status_code, 404)

    def test_caption_and_date_can_be_corrected(self):
        self.send(camera_photo())
        photo = Photo.objects.get()
        self.client.post(photo.get_absolute_url(), {"caption": " New leaves, pink ", "date": "2020-05-01"})
        photo.refresh_from_db()
        self.assertEqual((photo.caption, str(photo.date)), ("New leaves, pink", "2020-05-01"))
        self.assertContains(self.client.get(self.plant.get_absolute_url()), 'alt="New leaves, pink"')

    def test_photos_are_private_and_permissions_are_kept(self):
        self.send(camera_photo())
        photo = Photo.objects.get()
        addresses = [reverse("photo_file", args=[photo.pk, "full"]), photo.get_absolute_url()]
        self.client.logout()
        for address in addresses:
            self.assertEqual(self.client.get(address).status_code, 302)  # sent to the login screen
        self.client.force_login(self.viewer)
        for address in addresses:
            self.assertEqual(self.client.get(address).status_code, 200)
        self.assertNotContains(self.client.get(self.plant.get_absolute_url()), "Add photos")
        self.assertEqual(self.send(camera_photo()).status_code, 403)
        self.assertEqual(self.client.post(photo.get_absolute_url(), {"caption": "x"}).status_code, 403)
        self.assertEqual(self.client.post(reverse("delete_photo", args=[photo.pk])).status_code, 403)
        self.client.force_login(self.worker)
        self.assertEqual(self.client.post(reverse("delete_photo", args=[photo.pk])).status_code, 403)
        self.assertEqual(Photo.objects.count(), 1)

    def test_deleting_removes_the_files(self):
        self.send(camera_photo(), camera_photo())
        self.assertEqual(len(self.files()), 4)
        self.client.force_login(self.manager)
        first = Photo.objects.first()
        self.assertContains(self.client.get(first.get_absolute_url()), "Delete this photo")
        self.client.post(reverse("delete_photo", args=[first.pk]))
        self.assertEqual(len(self.files()), 2)
        # Deleting the plant takes its remaining photos with it.
        self.plant.delete()
        self.assertEqual((Photo.objects.count(), self.files()), (0, []))

    # The list in Edit records, where photos are gone through on a phone.

    def tick(self, action, *chosen, **more):
        sent = {"action": action, "_selected_action": [str(photo.pk) for photo in chosen], **more}
        return self.client.post(reverse("admin:collection_photo_changelist"), sent, follow=True)

    def test_the_list_in_edit_records_is_narrow_enough_for_a_phone(self):
        self.send(camera_photo())
        photo = Photo.objects.get()
        Photo.objects.filter(pk=photo.pk).update(caption="New leaves <pink>")
        page = self.client.get(reverse("admin:collection_photo_changelist"))
        # A tick box, the photo small, and one cell of words: nothing to slide sideways for.
        self.assertEqual(list(page.context["cl"].list_display), ["action_checkbox", "picture", "about"])
        self.assertContains(page, reverse("photo_file", args=[photo.pk, "small"]))
        record = reverse("admin:collection_photo_change", args=[photo.pk])
        self.assertContains(page, f'<a href="{record}"><b>{self.plant.number}</b></a><br>Talisia princeps<br>')
        self.assertContains(page, "15 Jun 2021 · on the public page · added by worker")
        self.assertContains(page, "New leaves &lt;pink&gt;")
        # Nothing is changed in the list itself, so it has no Save of its own.
        self.assertNotContains(page, 'name="_save"')
        Photo.objects.update(is_public=False, added_by=None)
        self.assertContains(self.client.get(reverse("admin:collection_photo_changelist")), ">15 Jun 2021 · private</span>")

    def test_ticked_photos_are_made_public_or_private_or_deleted_together(self):
        from django.contrib.admin.models import LogEntry
        self.send(camera_photo(), camera_photo(), camera_photo())
        one, two, three = Photo.objects.all()
        Photo.objects.filter(pk__in=[one.pk, two.pk]).update(is_public=False)
        # Only what was not public already is changed, and counted.
        self.assertContains(self.tick("make_public", one, two, three), "2 photos made public.")
        self.assertEqual(Photo.objects.filter(is_public=True).count(), 3)
        self.assertContains(self.tick("make_private", three), "1 photo made private.")
        self.assertEqual(list(Photo.objects.filter(is_public=False)), [three])
        self.assertContains(self.tick("make_private", three), "was private already")
        # Each change is in the photo's history in Edit records.
        self.assertEqual(
            sorted(LogEntry.objects.filter(user=self.worker).values_list("object_id", "change_message")),
            sorted([(str(one.pk), "Made public."), (str(two.pk), "Made public."), (str(three.pk), "Made private.")]),
        )
        # A worker is offered both, and not deleting.
        offered = self.client.get(reverse("admin:collection_photo_changelist"))
        self.assertContains(offered, "Make selected photos public")
        self.assertContains(offered, "Make selected photos private")
        self.assertNotContains(offered, "Delete selected photos")
        self.tick("delete_selected", one, post="yes")
        self.assertEqual(Photo.objects.count(), 3)
        # Someone who may only look is offered nothing, and changes nothing.
        self.client.force_login(user_with("looker", "view_photo"))
        self.assertNotContains(self.client.get(reverse("admin:collection_photo_changelist")), "Make selected")
        self.tick("make_public", three)
        self.assertFalse(Photo.objects.get(pk=three.pk).is_public)
        # A manager deletes the ticked ones, asked first, and their files go with them.
        self.client.force_login(self.manager)
        self.assertContains(self.tick("delete_selected", one, two), "Are you sure")
        self.assertEqual(Photo.objects.count(), 3)
        self.tick("delete_selected", one, two, post="yes")
        self.assertEqual(list(Photo.objects.all()), [three])
        self.assertEqual(self.files(), [f"{three.pk}-small.jpg", f"{three.pk}.jpg"])

    def test_workers_can_add_photos_but_not_delete_them(self):
        call_command("setup_roles", stdout=io.StringIO())
        from django.contrib.auth.models import Group
        worker = set(Group.objects.get(name="Worker").permissions.values_list("codename", flat=True))
        manager = set(Group.objects.get(name="Manager").permissions.values_list("codename", flat=True))
        self.assertTrue({"add_photo", "change_photo", "view_photo"} <= worker)
        self.assertNotIn("delete_photo", worker)
        self.assertNotIn("delete_loginfailure", worker)
        self.assertTrue({"delete_photo", "delete_loginfailure"} <= manager)


@override_settings(NUMBER_PREFIX="LR")
class PrefixTests(TestCase):
    """Numbers such as LR2027-1/A: prefix, year, serial, then a slash and the plant's letters."""

    @classmethod
    def setUpTestData(cls):
        cls.taxon = Taxon.objects.create(full_name="Carica papaya")
        cls.viewer = user_with("viewer")

    def test_the_prefix_and_slash_are_part_of_the_number(self):
        accession = Accession.objects.create(year=2027, taxon=self.taxon)
        plants = [Plant.objects.create(accession=accession) for _ in range(25)]
        self.assertEqual(accession.number, "LR2027-1")
        self.assertEqual([plants[0].number, plants[23].number, plants[24].number],
                         ["LR2027-1/A", "LR2027-1/Z", "LR2027-1/AA"])
        # Everything before the slash is the accession number.
        self.assertTrue(all(plant.number.split("/")[0] == accession.number for plant in plants))

    def test_an_accession_keeps_the_prefix_it_was_given(self):
        first = Accession.objects.create(year=2027, taxon=self.taxon)
        plant = Plant.objects.create(accession=first)
        with override_settings(NUMBER_PREFIX="XX"):
            first.notes = "edited after the setting changed"
            first.save()
            other = Accession.objects.create(year=2027, taxon=self.taxon)
        plant.refresh_from_db()
        self.assertEqual((first.number, plant.number, plant.former_numbers), ("LR2027-1", "LR2027-1/A", ""))
        # One run of numbers for the year, whatever the letters: see SubcollectionTests.
        self.assertEqual(other.number, "XX2027-2")
        self.assertEqual(Accession.objects.create(year=2027, taxon=self.taxon).number, "LR2027-3")

    def test_a_number_is_found_however_it_is_typed(self):
        plant = Plant.objects.create(accession=Accession.objects.create(year=2027, serial=12, taxon=self.taxon))
        Plant.objects.create(accession=Accession.objects.create(year=2027, serial=7, taxon=self.taxon))
        self.client.force_login(self.viewer)
        for typed in ("LR2027-12/A", "lr2027-12/a", "LR2027-12A", "2027-12/A", "2027-12a", "2027-12"):
            found = self.client.get(reverse("plant_list"), {"q": typed}).context["page"].object_list
            self.assertEqual(list(found), [plant], typed)

    def test_set_prefix_is_for_a_collection_entered_before_it_had_one(self):
        with override_settings(NUMBER_PREFIX=""):
            plant = Plant.objects.create(accession=Accession.objects.create(year=2020, serial=46, taxon=self.taxon))
        self.assertEqual(plant.number, "2020-46/A")
        call_command("set_prefix", "lr", stdout=io.StringIO())
        plant.refresh_from_db()
        self.assertEqual((plant.number, plant.accession.number, plant.accession.prefix),
                         ("LR2020-46/A", "LR2020-46", "LR"))
        # Setting up is not a renumbering: nothing is noted against the plant.
        self.assertEqual((plant.former_numbers, plant.events.count()), ("", 0))


@override_settings(NUMBER_PREFIX="LR", NUMBERS_MAY_CHANGE=True)
class RenumberingTests(TestCase):
    """While a collection is first being entered, a number follows a corrected acquisition year."""

    @classmethod
    def setUpTestData(cls):
        cls.taxon = Taxon.objects.create(full_name="Carica papaya")
        cls.boss = User.objects.create_superuser("boss", password="x")

    def setUp(self):
        Accession.objects.create(year=2024, serial=30, taxon=self.taxon)  # 2024 already has plants
        self.accession = Accession.objects.create(year=2026, serial=12, taxon=self.taxon)
        self.plants = [Plant.objects.create(accession=self.accession, label_exported_on=timezone.now())
                       for _ in range(2)]

    def correct_the_date(self, day="2024-05-01"):
        from datetime import date
        self.accession.date_acquired = date.fromisoformat(day)
        self.accession.save()
        for plant in self.plants:
            plant.refresh_from_db()

    def test_correcting_the_year_moves_the_number_to_that_year(self):
        self.correct_the_date()
        self.assertEqual(self.accession.number, "LR2024-31")  # the next free number in 2024
        self.assertEqual(self.accession.renumbered_from, "LR2026-12")
        self.assertEqual([plant.number for plant in self.plants], ["LR2024-31/A", "LR2024-31/B"])

    def test_the_old_number_is_kept_in_the_history_and_still_finds_the_plant(self):
        self.correct_the_date()
        first = self.plants[0]
        self.assertEqual(first.former_numbers, "LR2026-12/A")
        event = first.events.get()
        self.assertEqual((event.kind, event.note, event.date), ("renumbered", "Was LR2026-12/A.", timezone.localdate()))
        self.assertIsNone(first.label_exported_on)  # its label shows the old number
        self.client.force_login(self.boss)
        for typed in ("LR2026-12/A", "2026-12/a", "LR2026-12A"):
            found = self.client.get(reverse("plant_list"), {"q": typed}).context["page"].object_list
            self.assertEqual(list(found), [first], typed)
        self.assertContains(self.client.get(first.get_absolute_url(), follow=True), "Was LR2026-12/A.")

    def test_a_number_once_given_is_not_given_to_another_plant(self):
        self.correct_the_date()
        self.assertEqual(Accession.objects.create(year=2026, taxon=self.taxon).number, "LR2026-13")

    def test_a_second_correction_is_also_remembered(self):
        self.correct_the_date("2024-05-01")
        self.correct_the_date("2023-02-02")
        self.assertEqual(self.plants[0].number, "LR2023-1/A")
        self.assertEqual(self.plants[0].former_numbers, "LR2026-12/A LR2024-31/A")

    def test_only_a_changed_year_renumbers(self):
        self.correct_the_date("2026-03-03")  # same year as the number
        self.assertEqual(self.accession.number, "LR2026-12")
        # An accession whose number was deliberately kept from an older year (an imported
        # 2019-31, say) is not renumbered by an unrelated edit.
        from datetime import date
        kept = Accession.objects.create(year=2019, serial=31, taxon=self.taxon, date_acquired=date(2021, 1, 1))
        kept.notes = "something else"
        kept.save()
        self.assertEqual((kept.number, kept.renumbered_from), ("LR2019-31", None))
        self.assertFalse(Event.objects.filter(kind="renumbered").exists())

    def test_once_the_collection_is_entered_numbers_stay(self):
        with override_settings(NUMBERS_MAY_CHANGE=False):
            self.correct_the_date()
        self.assertEqual(self.accession.number, "LR2026-12")
        self.assertEqual([plant.number for plant in self.plants], ["LR2026-12/A", "LR2026-12/B"])
        self.assertFalse(Event.objects.exists())

    def test_the_editing_screen_says_what_will_happen_and_locks_the_number_afterwards(self):
        self.client.force_login(self.boss)
        address = reverse("admin:collection_accession_change", args=[self.accession.pk])
        page = self.client.get(address)
        self.assertContains(page, "gives the accession a new number in that year")
        self.assertIn("year", page.context["adminform"].form.fields)
        with override_settings(NUMBERS_MAY_CHANGE=False):
            page = self.client.get(address)
            self.assertContains(page, "The number stays as it is")
            for part in ("prefix", "year", "serial"):
                self.assertNotIn(part, page.context["adminform"].form.fields)
            plant_page = self.client.get(reverse("admin:collection_plant_change", args=[self.plants[0].pk]))
            for part in ("accession", "suffix"):
                self.assertNotIn(part, plant_page.context["adminform"].form.fields)

    def test_saving_in_the_editing_screen_reports_the_new_number(self):
        self.client.force_login(self.boss)
        address = reverse("admin:collection_accession_change", args=[self.accession.pk])
        form = self.client.get(address).context["adminform"].form
        data = {name: ("" if value is None else value) for name, value in form.initial.items()}
        data.update({"date_acquired": "2024-05-01", "extra": "{}", "taxon": str(self.taxon.pk)})
        plants = self.client.get(address).context["inline_admin_formsets"][0].formset
        data.update({f"{plants.prefix}-TOTAL_FORMS": 0, f"{plants.prefix}-INITIAL_FORMS": 0})
        response = self.client.post(address, data, follow=True)
        self.assertContains(response, "Renumbered LR2026-12 to LR2024-31.")
        self.assertEqual(Plant.objects.get(pk=self.plants[0].pk).number, "LR2024-31/A")


class RepeatedCheckTests(TestCase):
    """Pressing the same button again on the same day adds nothing to the history."""

    @classmethod
    def setUpTestData(cls):
        taxon = Taxon.objects.create(full_name="Carica papaya")
        cls.plant = Plant.objects.create(accession=Accession.objects.create(year=2027, taxon=taxon))
        cls.checker = user_with("checker", "add_event")

    def setUp(self):
        self.client.force_login(self.checker)

    def press(self, result="present", **more):
        address = reverse("plant_check", args=[self.plant.pk])
        return self.client.post(address, {"result": result, **more}, follow=True)

    def test_here_pressed_three_times_is_one_entry(self):
        self.assertContains(self.press(), "recorded as present.")
        for _ in range(2):
            self.assertContains(self.press(), "was already recorded as present today.")
        self.assertEqual(self.plant.events.count(), 1)

    def test_a_different_answer_or_a_note_is_still_recorded(self):
        self.press()
        self.press("not_found")
        self.press("not_found")
        self.press()                                  # found after all: that is news
        self.press(note="New leaf opening")           # so is a note
        self.assertEqual(
            [(event.result, event.note) for event in self.plant.events.order_by("created")],
            [("present", ""), ("not_found", ""), ("present", ""), ("present", "New leaf opening")],
        )

    def test_the_next_day_counts_again(self):
        self.press()
        yesterday = timezone.localdate() - timedelta(days=1)
        self.plant.events.update(date=yesterday)
        Plant.objects.filter(pk=self.plant.pk).update(last_checked=yesterday)
        self.press()
        self.assertEqual(self.plant.events.count(), 2)

    def test_died_twice_is_one_entry_and_found_alive_is_another(self):
        self.press("dead")
        self.press("dead")
        self.press()
        self.assertEqual([event.result for event in self.plant.events.order_by("created")], ["dead", "present"])
        self.assertEqual(Plant.objects.get(pk=self.plant.pk).status, "alive")


class NewLocationTests(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        build_sample_checklist()

    @classmethod
    def setUpTestData(cls):
        taxon = Taxon.objects.create(full_name="Carica papaya", botanical_name="Carica papaya")
        cls.plant = Plant.objects.create(accession=Accession.objects.create(year=2027, taxon=taxon))
        cls.worker = user_with("worker", "add_location", "add_event", "add_plant")
        cls.viewer = user_with("viewer", "add_event", "add_plant")

    def setUp(self):
        self.client.force_login(self.worker)

    def paths(self):
        return sorted(place.path for place in Location.objects.all())

    def test_a_typed_name_makes_the_places_that_are_missing(self):
        bench = Location.named("  Greenhouse >  Bench   3 ")
        self.assertEqual(self.paths(), ["Greenhouse", "Greenhouse > Bench 3"])
        self.assertEqual(Location.named("greenhouse > bench 3"), bench)  # capitals do not make a second one
        Location.named("Greenhouse > Bench 4")
        Location.named("Bench 3")                                         # not the same place as the one inside
        self.assertEqual(self.paths(), ["Bench 3", "Greenhouse", "Greenhouse > Bench 3", "Greenhouse > Bench 4"])
        self.assertIsNone(Location.named("  >  "))
        from django.core.exceptions import ValidationError
        with self.assertRaises(ValidationError):
            Location.named("x" * 101)

    def test_adding_one_on_the_check_page(self):
        page = self.client.get(reverse("check"))
        self.assertContains(page, "Add location")
        response = self.client.post(reverse("add_location"), {"name": "Greenhouse > Bench 3"}, follow=True)
        self.assertContains(response, "Added the location Greenhouse &gt; Bench 3.")
        # It is listed although no plant is there yet.
        self.assertContains(response, "no plants")
        again = self.client.post(reverse("add_location"), {"name": "greenhouse > bench 3"}, follow=True)
        self.assertContains(again, "is already a location")
        self.assertContains(self.client.post(reverse("add_location"), {"name": " "}, follow=True), "Type a name")
        self.assertEqual(Location.objects.count(), 2)

    def test_moving_a_plant_to_a_place_that_is_not_listed_yet(self):
        # No page asks this of a check any more (a plant is moved on Edit); the address still takes it.
        address = reverse("plant_check", args=[self.plant.pk])
        response = self.client.post(address, {"result": "wrong_location", "new_location": "Shade house"}, follow=True)
        self.assertContains(response, "recorded as wrong location.")
        self.assertEqual(Plant.objects.get(pk=self.plant.pk).location.path, "Shade house")

    def test_adding_a_plant_straight_into_a_new_place(self):
        self.assertContains(self.client.get(reverse("add_plant"), {"name": "Carica papaya"}), "Or a new location")
        self.client.post(reverse("add_plant"), {
            "full_name": "Carica papaya", "count": 2, "new_location": "Greenhouse > Bench 9", "legacy_number": "2, 3",
        })
        places = {plant.location.path for plant in Plant.objects.exclude(pk=self.plant.pk)}
        self.assertEqual(places, {"Greenhouse > Bench 9"})
        # A division can go to a new place too.
        self.client.post(reverse("add_to_accession", args=[self.plant.pk]), {
            "count": 1, "origin": "propagated", "new_location": "Window sill",
        })
        self.assertEqual(Plant.objects.get(propagated_from=self.plant).location.path, "Window sill")

    def test_a_name_that_is_too_long_is_refused_before_anything_is_saved(self):
        response = self.client.post(reverse("add_plant"), {
            "full_name": "Carica papaya", "count": 1, "new_location": "x" * 101,
        })
        self.assertContains(response, "That location name is too long.")
        self.assertEqual((Plant.objects.count(), Location.objects.count()), (1, 0))

    def test_only_people_allowed_to_add_locations_are_offered_it(self):
        self.client.force_login(self.viewer)
        self.assertNotContains(self.client.get(reverse("check")), "Add location")
        self.assertNotContains(self.client.get(reverse("add_plant"), {"name": "Carica papaya"}), "Or a new location")
        self.assertEqual(self.client.post(reverse("add_location"), {"name": "Shed"}).status_code, 403)
        address = reverse("plant_check", args=[self.plant.pk])
        response = self.client.post(address, {"result": "wrong_location", "new_location": "Shed"}, follow=True)
        self.assertContains(response, "nothing recorded")
        self.client.post(reverse("add_plant"), {"full_name": "Carica papaya", "count": 1, "new_location": "Shed"})
        self.assertEqual(Location.objects.count(), 0)


class NamesWithoutSpeciesTests(TestCase):
    """Plants known only to genus, and garden names hung on a genus."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        build_sample_checklist()

    @classmethod
    def setUpTestData(cls):
        cls.adder = user_with("adder", "add_plant", "change_plant")

    def setUp(self):
        self.client.force_login(self.adder)

    def test_sp_is_not_taken_for_a_species(self):
        for typed, full, latin, rest in [
            ("Medinilla species 'Gregori Hambali'", "Medinilla sp. 'Gregori Hambali'", "Medinilla", "sp. 'Gregori Hambali'"),
            ("Medinilla sp 'Gregori Hambali'", "Medinilla sp. 'Gregori Hambali'", "Medinilla", "sp. 'Gregori Hambali'"),
            ("Medinilla sp.", "Medinilla sp.", "Medinilla", "sp."),
            ("Begonia sp. U614", "Begonia sp. U614", "Begonia", "sp. U614"),
            ("Tillandsia sp. nov.", "Tillandsia sp. nov.", "Tillandsia", "sp. nov."),
            ("Hoya sp. aff. carnosa", "Hoya sp. aff. carnosa", "Hoya", "sp. aff. carnosa"),
            ("Phalaenopsis hybrid", "Phalaenopsis hybrid", "Phalaenopsis", "hybrid"),
            ("Medinilla spp", "Medinilla spp.", "Medinilla", "spp."),
            # The species is known here; only what follows it is not Latin.
            ("Hydrangea paniculata hybrid", "Hydrangea paniculata hybrid", "Hydrangea paniculata", "hybrid"),
            # Ordinary names are untouched, including ones that merely start like "sp".
            ("Hoya carnosa", "Hoya carnosa", "Hoya carnosa", ""),
            ("Medinilla speciosa", "Medinilla speciosa", "Medinilla speciosa", ""),
            ("Impatiens niamniamensis 'Here's Hybrid'", "Impatiens niamniamensis 'Here's Hybrid'",
             "Impatiens niamniamensis", "'Here's Hybrid'"),
        ]:
            parsed = parse_name(typed)
            self.assertEqual((parsed["full_name"], parsed["botanical_name"], parsed["cultivar"]), (full, latin, rest), typed)

    def test_the_genus_gives_the_family_and_nothing_is_made_up(self):
        page = self.client.get(reverse("add_plant"), {"name": "talisia species 'Gregori Hambali'"})
        self.assertContains(page, "This name gives no species")
        self.assertNotContains(page, "Did you mean")
        initial = page.context["form"].initial
        self.assertEqual(initial["full_name"], "Talisia sp. 'Gregori Hambali'")
        self.assertEqual((initial["family"], initial["group"], initial["name_status"]), ("Sapindaceae", "eudicot", "genus"))
        # The genus's author and range do not describe this plant.
        self.assertEqual((initial.get("author"), initial.get("native_range"), initial.get("powo_id")), ("", "", ""))

    @override_settings(LABEL_NAME_LENGTH=40)  # room for this name in full
    def test_saved_with_the_genus_as_its_latin_part(self):
        page = self.client.get(reverse("add_plant"), {"name": "Monstera 'Thai Constellation'"})
        data = {k: ("" if v is None else v) for k, v in page.context["form"].initial.items()}
        self.client.post(reverse("add_plant"), data)
        taxon = Taxon.objects.get()
        self.assertEqual(
            (taxon.full_name, taxon.botanical_name, taxon.cultivar, taxon.name_status, taxon.family.name),
            ("Monstera 'Thai Constellation'", "Monstera", "'Thai Constellation'", "genus", "Araceae"),
        )
        # On a label the genus is the part in italics.
        from .views import label_file
        rows = label_file(Plant.objects.all()).decode("utf-8-sig").splitlines()
        self.assertIn("Monstera 'Thai Constellation',Monstera,'Thai Constellation'", rows[1])

    def test_a_genus_alone_or_a_full_species_is_as_before(self):
        genus = self.client.get(reverse("add_plant"), {"name": "Talisia"}).context["form"].initial
        self.assertEqual((genus["author"], genus["name_status"]), ("Aubl.", "matched"))
        species = self.client.get(reverse("add_plant"), {"name": "Talisia princeps"}).context["form"].initial
        self.assertEqual((species["author"], species["name_status"]), ("Oliv.", "matched"))

    def test_the_grex_of_an_orchid(self):
        for rest, grex in [
            ("Lake Tahoe 'Blue Sky'", "Lake Tahoe"),
            ("Tainan Gold", "Tainan Gold"),
            # An apostrophe in the grex does not start the clone's name.
            ("Gardener's Delight 'Early'", "Gardener's Delight"),
            # The register spells Memoria out.
            ("Mem. Jane Doe 'Best'", "Memoria Jane Doe"),
            # A grex written in quotes, as it often is.
            ("'Lake Tahoe'", "Lake Tahoe"),
            ("'Lake Tahoe' 4N", "Lake Tahoe"),
            ("× Dominyi", "Dominyi"),
            # No grex at all.
            ("sp.", ""), ("hybrid", ""), ("sp. 'Gregori Hambali'", ""), ("(pink form)", ""), ("", ""),
        ]:
            self.assertEqual(grex_of(rest), grex, rest)

    def test_an_orchid_grex_links_to_the_orchid_register(self):
        orchids = Family.objects.create(name="Orchidaceae", group="monocot")
        dogbanes = Family.objects.create(name="Apocynaceae", group="eudicot")

        def page_of(name, family):
            parsed = parse_name(name)
            del parsed["qualifier"]
            taxon = Taxon.objects.create(family=family, name_status="genus", **parsed)
            plant = Plant.objects.create(accession=Accession.objects.create(year=2027, taxon=taxon))
            return self.client.get(plant.get_absolute_url(), follow=True)

        search = "orchidregister/orchidresults.asp?grex="
        page = page_of("Cattleya Lake Tahoe 'Blue Sky'", orchids)
        self.assertContains(page, search + "Lake+Tahoe&amp;wild=on")
        self.assertContains(page, "Genus matched, no species given · <a")
        self.assertContains(page, "Look up in the orchid register")
        # The genus is left out, so an abbreviated or an old one does not matter.
        self.assertContains(page_of("Blc. Gardener's Delight 'Early'", orchids), search + "Gardener%27s+Delight&amp;wild=on")
        # Not for a species of orchid, an orchid with no grex, or a plant of another family.
        for name, family in [
            ("Phalaenopsis bellina 'Coerulea'", orchids), ("Dendrobium sp.", orchids),
            ("Phalaenopsis", orchids), ("Hoya Mathilde", dogbanes),
        ]:
            self.assertNotContains(page_of(name, family), "orchid register", msg_prefix=name)
        # A name with no Latin part gives no grex to search for.
        loose = Taxon.objects.create(full_name="Jewel orchid from the market", cultivar="Jewel orchid from the market", family=orchids)
        plant = Plant.objects.create(accession=Accession.objects.create(year=2027, taxon=loose))
        self.assertNotContains(self.client.get(plant.get_absolute_url(), follow=True), "orchid register")

    def test_names_already_recorded_are_split_again(self):
        import importlib
        from django.apps import apps
        family = Family.objects.create(name="Melastomataceae")
        stale = Taxon.objects.create(
            full_name="Medinilla species 'Gregori Hambali'", botanical_name="Medinilla species",
            cultivar="'Gregori Hambali'", family=family, common_name="kept",
        )
        # Two spellings of one name: the second cannot take the same tidied name.
        Taxon.objects.create(full_name="Begonia sp. U614", botanical_name="Begonia sp.", cultivar="U614")
        twin = Taxon.objects.create(full_name="Begonia species U614", botanical_name="Begonia species", cultivar="U614")
        fine = Taxon.objects.create(full_name="Hoya carnosa", botanical_name="Hoya carnosa")
        importlib.import_module("collection.migrations.0008_name_without_species").reparse(apps, None)
        stale.refresh_from_db(); twin.refresh_from_db(); fine.refresh_from_db()
        self.assertEqual(
            (stale.full_name, stale.botanical_name, stale.cultivar, stale.common_name, stale.family),
            ("Medinilla sp. 'Gregori Hambali'", "Medinilla", "sp. 'Gregori Hambali'", "kept", family),
        )
        self.assertEqual((twin.full_name, twin.botanical_name, twin.cultivar), ("Begonia species U614", "Begonia", "sp. U614"))
        self.assertEqual((fine.full_name, fine.botanical_name), ("Hoya carnosa", "Hoya carnosa"))


class AddPlantConvenienceTests(TestCase):
    """The location is carried over from the plant added before, and photos can be added at once."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        build_sample_checklist()

    @classmethod
    def setUpTestData(cls):
        cls.adder = user_with("adder", "add_plant", "add_photo")
        cls.plain = user_with("plain", "add_plant")
        cls.bench = Location.objects.create(name="Bench 1", kind="bench")

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        settings = override_settings(MEDIA_ROOT=folder.name)
        settings.enable()
        self.addCleanup(settings.disable)
        self.client.force_login(self.adder)

    def form(self, name="Talisia princeps"):
        return self.client.get(reverse("add_plant"), {"name": name}).context["form"]

    def add(self, **more):
        return self.client.post(reverse("add_plant"), {"full_name": "Talisia princeps", "count": 1, **more}, follow=True)

    def test_the_next_plant_is_offered_the_same_location(self):
        self.assertIsNone(self.form().initial.get("location"))
        self.add(location=self.bench.pk)
        form = self.form("Monstera deliciosa")
        self.assertEqual(form.initial["location"], self.bench.pk)
        self.assertIn("Where you put the last plant you added", form.fields["location"].help_text)

    def test_but_not_hours_later_and_not_for_someone_else(self):
        self.add(location=self.bench.pk)
        session = self.client.session
        session["last_location"] = {**session["last_location"], "at": session["last_location"]["at"] - 3 * 3600}
        session.save()
        self.assertIsNone(self.form().initial.get("location"))
        self.add(location=self.bench.pk)
        self.client.force_login(self.plain)
        self.assertIsNone(self.form().initial.get("location"))

    def test_a_removed_location_is_not_offered(self):
        place = Location.objects.create(name="Temporary shelf")
        self.add(location=place.pk)
        Plant.objects.all().delete()
        place.delete()
        self.assertIsNone(self.form().initial.get("location"))

    def test_saving_without_a_location_says_so(self):
        response = self.add()
        self.assertContains(response, "No location was given.")
        self.assertNotContains(self.add(location=self.bench.pk, legacy_number="2"), "No location was given.")
        # Leaving it out once does not forget where the plants before it went.
        self.add(legacy_number="3")
        self.assertEqual(self.form().initial["location"], self.bench.pk)
        # Whoever may edit lands on Edit, and the message names the panel there that
        # holds the location.
        self.client.force_login(user_with("editor", "add_plant", "change_plant"))
        page = self.add(legacy_number="4")
        self.assertContains(page, "set it under “This plant” below.")
        self.assertContains(page, "<h2>This plant ")

    def test_photos_chosen_on_the_form_are_saved_with_the_plant(self):
        self.assertContains(self.client.get(reverse("add_plant"), {"name": "Talisia princeps"}), 'id="plant-photos"')
        response = self.add(count=2, photos=[camera_photo(name="a.jpg"), camera_photo(name="b.jpg")], taken=["2022-01-02"])
        self.assertContains(response, "2 photos added.")
        first, second = Plant.objects.order_by("suffix")
        self.assertEqual((first.photos.count(), second.photos.count()), (2, 0))
        # The first picture says when it was taken itself; the browser's date is the fallback.
        self.assertEqual({str(photo.date) for photo in first.photos.all()}, {"2021-06-15"})
        self.assertEqual({photo.added_by for photo in first.photos.all()}, {self.adder})

    def test_a_file_that_is_not_a_picture_does_not_stop_the_plant_being_added(self):
        notes = SimpleUploadedFile("notes.txt", b"not a picture", content_type="text/plain")
        response = self.add(photos=[notes])
        self.assertContains(response, "could not be opened as a picture")
        self.assertEqual((Plant.objects.count(), Photo.objects.count()), (1, 0))

    def test_photos_need_permission(self):
        self.client.force_login(self.plain)
        self.assertNotContains(self.client.get(reverse("add_plant"), {"name": "Talisia princeps"}), 'id="plant-photos"')
        self.add(photos=[camera_photo()])
        self.assertEqual((Plant.objects.count(), Photo.objects.count()), (1, 0))


class MorePlantsForAnAccessionTests(TestCase):
    """Two plants were entered; two more that arrived with them turn up later."""

    @classmethod
    def setUpTestData(cls):
        taxon = Taxon.objects.create(full_name="Adenium obesum", botanical_name="Adenium obesum")
        cls.accession = Accession.objects.create(year=2024, serial=6, taxon=taxon)
        cls.first, cls.second = [Plant.objects.create(accession=cls.accession) for _ in range(2)]
        cls.adder = user_with("adder", "add_plant")
        cls.boss = User.objects.create_superuser("boss", password="x")

    def setUp(self):
        self.client.force_login(self.adder)
        self.address = reverse("add_to_accession", args=[self.first.pk])

    def numbers(self):
        return list(self.accession.plants.values_list("number", flat=True))

    def test_the_plant_page_leads_to_it(self):
        self.assertContains(self.client.get(self.first.get_absolute_url()), "Add plants to this accession")
        page = self.client.get(self.address)
        self.assertContains(page, "Add plants to accession 2024-6")
        self.assertContains(page, "has 2 plants so far")

    def test_plants_that_arrived_with_the_others_join_without_a_parent(self):
        response = self.client.post(self.address, {"count": 2, "origin": "same", "legacy_number": "665, 666"}, follow=True)
        self.assertContains(response, "Added 2024-6/C to 2024-6/D to accession 2024-6.")
        self.assertEqual(self.numbers(), ["2024-6/A", "2024-6/B", "2024-6/C", "2024-6/D"])
        new = Plant.objects.filter(suffix__gt=2).order_by("suffix")
        self.assertEqual([(plant.legacy_number, plant.propagated_from) for plant in new], [("665", None), ("666", None)])
        self.assertEqual(Accession.objects.count(), 1)

    def test_divisions_are_linked_to_the_plant_they_came_from(self):
        response = self.client.post(self.address, {"count": 1, "origin": "propagated"}, follow=True)
        self.assertContains(response, "propagated from 2024-6/A")
        self.assertEqual(Plant.objects.get(number="2024-6/C").propagated_from, self.first)

    def test_it_asks_which_and_counts_the_old_numbers(self):
        self.assertContains(self.client.post(self.address, {"count": 1}), "This field is required.")
        page = self.client.post(self.address, {"count": 2, "origin": "same", "legacy_number": "665, 666, 667"})
        self.assertContains(page, "That is 3 old numbers for 2 plants.")
        self.assertEqual(len(self.numbers()), 2)
        # Fewer numbers than plants is fine: the rest have none.
        self.client.post(self.address, {"count": 2, "origin": "same", "legacy_number": "665"})
        self.assertEqual(sorted(Plant.objects.values_list("legacy_number", flat=True)), ["", "", "", "665"])

    def test_add_plant_also_takes_an_old_number_for_each_plant(self):
        self.client.post(reverse("add_plant"), {"full_name": "Adenium arabicum", "count": 3, "legacy_number": "70, 71"})
        new = Plant.objects.filter(accession__taxon__full_name="Adenium arabicum").order_by("suffix")
        self.assertEqual([plant.legacy_number for plant in new], ["70", "71", ""])
        page = self.client.post(reverse("add_plant"), {"full_name": "Adenium boehmianum", "count": 1, "legacy_number": "80, 81"})
        self.assertContains(page, "That is 2 old numbers for 1 plant.")

    def edit_records(self, *rows, **main):
        """Save the accession in Edit records with new plant rows added at the bottom."""
        self.client.force_login(self.boss)
        address = reverse("admin:collection_accession_change", args=[self.accession.pk])
        page = self.client.get(address)
        data = {k: ("" if v is None else v) for k, v in page.context["adminform"].form.initial.items()}
        data.pop("extra", None)
        data.update(main)
        formset = page.context["inline_admin_formsets"][0].formset
        forms = list(formset.forms)
        data.update({f"{formset.prefix}-TOTAL_FORMS": len(forms) + len(rows), f"{formset.prefix}-INITIAL_FORMS": len(forms)})
        for index, form in enumerate(forms):
            for name in form.fields:
                value = form.initial.get(name, "")
                data[f"{formset.prefix}-{index}-{name}"] = "" if value is None else value
            data[f"{formset.prefix}-{index}-id"] = str(form.instance.pk)
            data[f"{formset.prefix}-{index}-accession"] = str(self.accession.pk)
        for index, row in enumerate(rows, start=len(forms)):
            blank = {"legacy_number": "", "location": "", "status": "alive", "value": "", "notes": "",
                     "id": "", "accession": str(self.accession.pk)}
            data.update({f"{formset.prefix}-{index}-{name}": value for name, value in {**blank, **row}.items()})
        return self.client.post(address, data, follow=True)

    def test_rows_added_in_edit_records_become_plants_even_when_left_blank(self):
        response = self.edit_records({}, {"legacy_number": "666"})
        self.assertContains(response, "was changed successfully")
        self.assertEqual(self.numbers(), ["2024-6/A", "2024-6/B", "2024-6/C", "2024-6/D"])
        self.assertEqual(Plant.objects.get(number="2024-6/D").legacy_number, "666")

    def test_saving_in_edit_records_without_adding_changes_nothing(self):
        self.edit_records()
        self.assertEqual(self.numbers(), ["2024-6/A", "2024-6/B"])
        self.assertFalse(Event.objects.exists())

    def test_an_emptied_extra_box_does_not_stop_the_save(self):
        # The box for imported leftovers shows "{}" when there are none. Clearing it, which
        # is a natural thing to do, used to make the whole save fail with a server error.
        Accession.objects.filter(pk=self.accession.pk).update(extra={"Pot size": "4 inch"})
        response = self.edit_records({}, extra="")
        self.assertContains(response, "was changed successfully")
        self.accession.refresh_from_db()
        self.assertEqual((self.accession.extra, len(self.numbers())), ({}, 3))

    def test_the_same_holds_when_a_plant_is_edited(self):
        self.client.force_login(self.boss)
        Plant.objects.filter(pk=self.first.pk).update(extra={"Bench": "old 12"})
        address = reverse("admin:collection_plant_change", args=[self.first.pk])
        page = self.client.get(address)
        self.assertIn("extra", page.context["adminform"].form.fields)
        data = {k: ("" if v is None else v) for k, v in page.context["adminform"].form.initial.items()}
        data.update({"extra": "", "notes": "repotted"})
        events = page.context["inline_admin_formsets"][0].formset
        data.update({f"{events.prefix}-TOTAL_FORMS": 0, f"{events.prefix}-INITIAL_FORMS": 0})
        self.assertContains(self.client.post(address, data, follow=True), "was changed successfully")
        self.first.refresh_from_db()
        self.assertEqual((self.first.extra, self.first.notes), ({}, "repotted"))

    def test_the_extra_box_is_only_shown_when_it_holds_something(self):
        self.client.force_login(self.boss)
        accession = reverse("admin:collection_accession_change", args=[self.accession.pk])
        plant = reverse("admin:collection_plant_change", args=[self.first.pk])
        for address in (accession, plant):
            self.assertNotIn("extra", self.client.get(address).context["adminform"].form.fields)
        Accession.objects.filter(pk=self.accession.pk).update(extra={"Pot size": "4 inch"})
        Plant.objects.filter(pk=self.first.pk).update(extra={"Bench": "old 12"})
        for address in (accession, plant):
            self.assertIn("extra", self.client.get(address).context["adminform"].form.fields)


# A few grexes in the layout that build_grexes reads, with rows it should pass over: one
# listed twice, one with no grex, and a cultivar of a species. Then Kew's rows for some of
# their genera, to stand in for the real checklist beside them.
GREXES = """full_name,botanical_name,cultivar,family
Cattleya Bow Bells,Cattleya,Bow Bells,Orchidaceae
Cattleya Memoria Jane Doe,Cattleya,Memoria Jane Doe,Orchidaceae
Cattlianthe Jewel Box,Cattlianthe,Jewel Box,Orchidaceae
Sophrolaeliocattleya Jewel Box,Sophrolaeliocattleya,Jewel Box,Orchidaceae
Dendrobium Emma White,Dendrobium,Emma White,Orchidaceae
Paphiopedilum Maudiae,Paphiopedilum,Maudiae,Orchidaceae
Calanthe Dominyi,Calanthe,Dominyi,Orchidaceae
Cattleya Bow Bells,Cattleya,Bow Bells,Orchidaceae
Cattleya,Cattleya,,Orchidaceae
Cattleya bicolor Alba,Cattleya bicolor,Alba,Orchidaceae
"""
ORCHID_KEW = KEW.splitlines()[0] + """
21|Genus|Accepted|Orchidaceae||Cattleya|Lindl.|21|
22|Species|Accepted|Orchidaceae|Brazil|Cattleya bicolor|Lindl.|22|1-1
23|Genus|Accepted|Orchidaceae||Dendrobium|Sw.|23|
24|Genus|Accepted|Orchidaceae||Paphiopedilum|Pfitzer|24|
25|Genus|Artificial Hybrid|Orchidaceae||× Sophrolaeliocattleya|Hurst|25|
26|Genus|Artificial Hybrid|Araliaceae||× Fatshedera|Guillaumin|26|
27|Species|Artificial Hybrid|Araliaceae||× Fatshedera lizei|(Cochet) Guillaumin|27|77-1
"""
GREX_FOLDER = tempfile.mkdtemp()


def build_sample_grexes():
    folder = Path(GREX_FOLDER)
    (folder / "wcvp_names.csv").write_text(ORCHID_KEW, encoding="utf-8")
    checklist.build(folder / "wcvp_names.csv", "2026-12-03", target=folder / "names.sqlite3")
    (folder / "grexes.csv").write_text(GREXES, encoding="utf-8")
    grexes.build(folder / "grexes.csv", "2026-12-24", target=folder / "grexes.sqlite3")


@override_settings(DATA_DIR=GREX_FOLDER)
class GrexListTests(TestCase):
    """Orchid hybrids looked up in a list of grexes, which Kew's checklist does not hold."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        build_sample_grexes()

    @classmethod
    def setUpTestData(cls):
        cls.adder = user_with("adder", "add_plant", "change_plant", "change_taxon")

    def setUp(self):
        self.client.force_login(self.adder)

    def looked_up(self, name):
        """What the list says of a typed name: the kind of answer and the names it offers."""
        parsed = parse_name(name)
        found = grexes.check(parsed["botanical_name"], parsed["cultivar"])
        return found and (found.kind, [grex.full for grex in found.names])

    def page(self, name):
        return self.client.get(reverse("add_plant"), {"name": name})

    def test_the_list_is_built_from_a_file_of_grexes(self):
        from django.core.management.base import CommandError
        # Seven of the ten rows: one is there twice, one has no grex, one is no genus alone.
        self.assertEqual(grexes.version(), "7 grexes, built 2026-12-24")
        with tempfile.TemporaryDirectory() as folder, override_settings(DATA_DIR=Path(folder)):
            source = Path(folder) / "list.csv"
            self.assertFalse(grexes.available())
            with self.assertRaisesMessage(CommandError, "There is no file at"):
                call_command("build_grexes", str(source))
            source.write_text("genus,grex\nCattleya,Bow Bells\n", encoding="utf-8")
            with self.assertRaisesMessage(CommandError, "list.csv has no column named botanical_name or cultivar"):
                call_command("build_grexes", str(source))
            self.assertFalse(grexes.available())
            # As a spreadsheet saves it, with a mark at the start of the file.
            source.write_text("\ufeffbotanical_name,cultivar\nCattleya,Bow Bells\n", encoding="utf-8")
            out = io.StringIO()
            call_command("build_grexes", str(source), stdout=out)
            self.assertIn("1 grexes ready", out.getvalue())
            self.assertEqual(grexes.complete("Cattleya B"), ["Cattleya Bow Bells"])

    def test_what_follows_the_grex_is_kept(self):
        for cultivar, parts in [
            ("Bow Bells 'Serene' AM/AOS", ("Bow Bells", "'Serene' AM/AOS")),
            ("Bow Bells", ("Bow Bells", "")),
            ("'Bow Bells' 4N", ("Bow Bells", "4N")),
            ("Mem. Jane Doe 'Best'", ("Memoria Jane Doe", "'Best'")),
            ("× Dominyi", ("Dominyi", "")),
            ("sp. 'Gregori Hambali'", ("", "")),
        ]:
            with self.subTest(cultivar=cultivar):
                self.assertEqual(split_grex(cultivar), parts)

    def test_a_grex_is_found_as_typed_or_written_another_way(self):
        for typed, kind, offered in [
            ("Cattleya Bow Bells 'Serene'", "listed", ["Cattleya Bow Bells 'Serene'"]),
            ("Cattleya Bow bells", "written", ["Cattleya Bow Bells"]),
            ("Cattleya Mem. Jane Doe 'Best'", "written", ["Cattleya Memoria Jane Doe 'Best'"]),
            ("Paphiopedilum 'Maudiae'", "written", ["Paphiopedilum Maudiae"]),
            ("Calanthe × Dominyi", "written", ["Calanthe Dominyi"]),
        ]:
            with self.subTest(typed=typed):
                self.assertEqual(self.looked_up(typed), (kind, offered))

    def test_an_abbreviated_genus_is_spelled_out(self):
        # An abbreviation ends in a full stop, and its letters are the genus's own, in
        # order from the first.
        for typed, offered in [
            ("Den. Emma White", ["Dendrobium Emma White"]),
            ("Slc. Jewel Box 'Gem'", ["Sophrolaeliocattleya Jewel Box 'Gem'"]),
            ("Ctt. Jewel Box", ["Cattlianthe Jewel Box"]),
        ]:
            with self.subTest(typed=typed):
                self.assertEqual(self.looked_up(typed), ("written", offered))
        self.assertIsNone(self.looked_up("Dra. Emma White"))   # no genus in the list has d, r, a in that order
        self.assertIsNone(self.looked_up("Den Emma White"))    # no full stop, so a genus the list lacks
        # One letter fits several genera; the grex settles which.
        self.assertEqual([grex.name for grex in grexes.check("C.", "Jewel Box").names], ["Cattlianthe Jewel Box"])

    def test_a_grex_under_another_genus_or_misspelled_is_offered(self):
        moved = ["Cattlianthe Jewel Box 'Gem'", "Sophrolaeliocattleya Jewel Box 'Gem'"]
        self.assertEqual(self.looked_up("Cattleya Jewel Box 'Gem'"), ("elsewhere", moved))
        self.assertEqual(self.looked_up("Den. Jewel Box 'Gem'"), ("elsewhere", moved))
        self.assertEqual(self.looked_up("Dendrobium Ema White"), ("similar", ["Dendrobium Emma White"]))
        self.assertEqual(self.looked_up("Dendrobium Road Runner"), ("none", []))

    def test_only_a_grex_in_a_genus_the_list_has_is_looked_up(self):
        for typed in ("Hoya Mathilde", "Hoya 'Mathilde'", "Dendrobium sp.", "Dendrobium", "Cattleya bicolor 'Alba'"):
            with self.subTest(typed=typed):
                self.assertIsNone(self.looked_up(typed))

    def test_a_grex_typed_without_capitals_is_recognised(self):
        found = grexes.typed_small("Cattleya bow bells", "'Serene'")
        self.assertEqual([grex.full for grex in found.names], ["Cattleya Bow Bells 'Serene'"])
        self.assertIsNone(grexes.typed_small("Cattleya bow bell", ""))   # a slip in a species is not a grex
        self.assertIsNone(grexes.typed_small("Cattleya", "Bow Bells"))

    def test_typing_suggests_species_and_grexes(self):
        def typing(text):
            return self.client.get(reverse("name_suggestions"), {"q": text}).json()["names"]

        # A capital after the genus means a grex, so those come first; small, a species.
        self.assertEqual(typing("Cattleya B"), ["Cattleya Bow Bells", "Cattleya bicolor"])
        self.assertEqual(typing("Cattleya b"), ["Cattleya bicolor", "Cattleya Bow Bells"])
        self.assertEqual(typing("cattleya bow"), ["Cattleya Bow Bells"])
        # No grex until the genus is typed whole.
        self.assertEqual(typing("Catt"), ["Cattleya bicolor"])
        self.assertEqual(typing("Den. Em"), [])

    def test_add_plant_says_what_the_list_has(self):
        listed = self.page("Cattleya Bow Bells 'Serene'")
        self.assertContains(listed, "The genus <strong><i>Cattleya</i></strong> is in the Kew checklist, in Orchidaceae.")
        self.assertContains(listed, "<strong>Cattleya Bow Bells</strong> is in the orchid grex list.")
        self.assertContains(listed, "the grex list built on this computer (7 grexes, built 2026-12-24)")
        self.assertEqual(listed.context["form"].initial["family"], "Orchidaceae")

        # A name is only offered: what was typed stays in the box.
        short = self.page("Den. Emma White 'Snow'")
        self.assertContains(short, "The orchid grex list has this grex as:")
        self.assertContains(short, '<a href="?name=Dendrobium%20Emma%20White%20%27Snow%27">Dendrobium Emma White</a>')
        self.assertContains(short, "Choose a name to use it, or keep what you typed.")
        self.assertEqual(short.context["form"].initial["full_name"], "Den. Emma White 'Snow'")
        chosen = self.page("Dendrobium Emma White 'Snow'")
        self.assertContains(chosen, "<strong>Dendrobium Emma White</strong> is in the orchid grex list.")
        self.assertEqual(chosen.context["form"].initial["family"], "Orchidaceae")

        moved = self.page("Cattleya Jewel Box")
        self.assertContains(moved, "<strong>Jewel Box</strong> is not in the orchid grex list under Cattleya. It is there under:")
        self.assertContains(moved, '<a href="?name=Cattlianthe%20Jewel%20Box">Cattlianthe Jewel Box</a>')
        self.assertContains(moved, ">Sophrolaeliocattleya Jewel Box</a>")

        slip = self.page("Dendrobium Ema White")
        self.assertContains(slip, "<strong>Dendrobium Ema White</strong> is not in the orchid grex list. Did you mean:")
        self.assertContains(slip, ">Dendrobium Emma White</a>")

        absent = self.page("Dendrobium Road Runner")
        self.assertContains(absent, "is not in the orchid grex list, which does not hold every grex.")
        self.assertNotContains(absent, "Choose a name to use it")

        small = self.page("cattleya bow bells")
        self.assertContains(small, "<strong>Cattleya bow bells</strong> is not in the Kew checklist")
        self.assertContains(small, '<a href="?name=Cattleya%20Bow%20Bells">Cattleya Bow Bells</a>')

    def test_add_plant_says_nothing_of_the_list_for_other_names(self):
        for name in ("Cattleya bicolor", "Cattleya bicolor 'Alba'", "Hoya Mathilde", "Dendrobium sp.", "Dendrobium"):
            with self.subTest(name=name):
                self.assertNotContains(self.page(name), "orchid grex list")
        # A name already in Talisia was settled when it was first added.
        Taxon.objects.create(full_name="Den. Emma White", botanical_name="Den.", cultivar="Emma White")
        here = self.page("Den. Emma White")
        self.assertContains(here, "is already in Talisia")
        self.assertNotContains(here, "orchid grex list")

    def test_edit_says_the_same_when_a_new_name_is_checked(self):
        taxon = Taxon.objects.create(full_name="Dendrobium sp.", botanical_name="Dendrobium", cultivar="sp.")
        plant = Plant.objects.create(accession=Accession.objects.create(year=2027, taxon=taxon))
        url = reverse("edit_plant", args=[plant.pk])
        form = self.client.get(url).context["form"]
        sent = {name: "" if form.initial.get(name) is None else form.initial[name] for name in form.fields}
        page = self.client.post(url, {**sent, "full_name": "Den. Emma White", "check_name": "1"})
        self.assertContains(page, '<a href="?name=Dendrobium%20Emma%20White">Dendrobium Emma White</a>')
        self.assertEqual(Taxon.objects.get().full_name, "Dendrobium sp.")   # nothing is saved by a check

    @override_settings(DATA_DIR=EMPTY_FOLDER)
    def test_everything_works_without_the_list(self):
        self.assertEqual(grexes.version(), "")
        self.assertIsNone(self.looked_up("Cattleya Bow Bells"))
        self.assertEqual(grexes.complete("Cattleya B"), [])
        page = self.page("Cattleya Bow Bells")
        self.assertContains(page, "Name checking is not set up on this computer")
        self.assertNotContains(page, "grex list")


@override_settings(DATA_DIR=GREX_FOLDER)
class HybridGenusTests(TestCase):
    """A genus that is itself a hybrid, which Kew writes with the sign in front."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        build_sample_grexes()

    @classmethod
    def setUpTestData(cls):
        cls.adder = user_with("adder", "add_plant", "change_plant", "change_taxon")

    def setUp(self):
        self.client.force_login(self.adder)

    def checked(self, name):
        return self.client.get(reverse("add_plant"), {"name": name})

    def added(self, name):
        """The page a typed name is checked on, and the name recorded when the form is
        sent as the page filled it in."""
        page = self.checked(name)
        data = {k: ("" if v is None else v) for k, v in page.context["form"].initial.items()}
        sent = self.client.post(reverse("add_plant"), data)
        self.assertEqual(sent.status_code, 302, sent.context and (sent.context["form"].errors, sent.context.get("same")))
        return page, Plant.objects.order_by("-created").first().accession.taxon

    def test_a_grex_on_a_hybrid_genus_is_written_without_the_sign(self):
        page, taxon = self.added("Sophrolaeliocattleya Jewel Box 'Gem'")
        # Kew is quoted as it writes the genus; the name in the box is as it will be saved.
        self.assertContains(page, "The genus <strong><i>× Sophrolaeliocattleya</i></strong> is in the Kew checklist, in Orchidaceae.")
        self.assertContains(page, "<strong>Sophrolaeliocattleya Jewel Box</strong> is in the orchid grex list.")
        self.assertEqual(page.context["form"].initial["full_name"], "Sophrolaeliocattleya Jewel Box 'Gem'")
        self.assertEqual(
            (taxon.full_name, taxon.botanical_name, taxon.cultivar, taxon.is_hybrid, taxon.name_status, taxon.family.name),
            ("Sophrolaeliocattleya Jewel Box 'Gem'", "Sophrolaeliocattleya", "Jewel Box 'Gem'", False, "genus", "Orchidaceae"),
        )
        own = self.client.get(Plant.objects.get().get_absolute_url(), follow=True)
        self.assertContains(own, "<i>Sophrolaeliocattleya</i> Jewel Box &#x27;Gem&#x27;")
        self.assertContains(own, "orchidresults.asp?grex=Jewel+Box&amp;wild=on")

    def test_typed_with_the_sign_it_is_the_same_name(self):
        self.added("Sophrolaeliocattleya Jewel Box 'Gem'")
        for typed in ("× Sophrolaeliocattleya Jewel Box 'Gem'", "x Sophrolaeliocattleya Jewel Box 'Gem'"):
            with self.subTest(typed=typed):
                page = self.checked(typed)
                self.assertContains(page, "is already in Talisia")
                self.assertEqual(page.context["form"].initial["full_name"], "Sophrolaeliocattleya Jewel Box 'Gem'")
        # A name new to Talisia, typed with the sign, is recorded without it.
        _, taxon = self.added("× Sophrolaeliocattleya Jewel Box 'Ruby'")
        self.assertEqual((taxon.full_name, taxon.botanical_name), ("Sophrolaeliocattleya Jewel Box 'Ruby'", "Sophrolaeliocattleya"))
        self.assertEqual(Taxon.objects.count(), 2)

    def test_a_species_of_a_hybrid_genus_keeps_the_sign(self):
        page, taxon = self.added("fatshedera lizei")
        self.assertContains(page, "Found in the Kew checklist: <strong><i>× Fatshedera lizei</i> (Cochet) Guillaumin</strong>")
        self.assertEqual(page.context["form"].initial["full_name"], "× Fatshedera lizei")
        self.assertEqual(
            (taxon.full_name, taxon.botanical_name, taxon.cultivar, taxon.is_hybrid, taxon.name_status, taxon.powo_id),
            ("× Fatshedera lizei", "× Fatshedera lizei", "", True, "matched", "77-1"),
        )
        self.assertContains(self.client.get(Plant.objects.get().get_absolute_url(), follow=True), "<i>× Fatshedera lizei</i>")
        # Typed with the sign it is found again, and a cultivar of it has the species as its Latin part.
        self.assertContains(self.checked("x Fatshedera lizei"), "is already in Talisia")
        _, cultivar = self.added("× Fatshedera lizei 'Variegata'")
        self.assertEqual((cultivar.botanical_name, cultivar.cultivar, cultivar.powo_id), ("× Fatshedera lizei", "'Variegata'", "77-1"))

    def test_names_already_recorded_with_the_sign_are_split_again(self):
        import importlib
        from django.apps import apps
        orchids = Family.objects.create(name="Orchidaceae")
        # As such names were saved: no Latin part, the whole name as the cultivar.
        grex = Taxon.objects.create(
            full_name="× Sophrolaeliocattleya Jewel Box 'Gem'", cultivar="× Sophrolaeliocattleya Jewel Box 'Gem'",
            family=orchids, common_name="kept", name_status="genus",
        )
        species = Taxon.objects.create(full_name="× Fatshedera lizei", cultivar="× Fatshedera lizei", powo_id="77-1")
        # Two spellings of one name: the second cannot take the name the first already has.
        Taxon.objects.create(full_name="Brassocattleya 'Maikai'", botanical_name="Brassocattleya", cultivar="'Maikai'")
        twin = Taxon.objects.create(full_name="× Brassocattleya 'Maikai'", cultivar="× Brassocattleya 'Maikai'")
        fine = Taxon.objects.create(full_name="Citrus × junos", botanical_name="Citrus × junos", is_hybrid=True)
        importlib.import_module("collection.migrations.0029_hybrid_genus_sign").reparse(apps, None)
        for taxon in (grex, species, twin, fine):
            taxon.refresh_from_db()
        self.assertEqual(
            (grex.full_name, grex.botanical_name, grex.cultivar, grex.is_hybrid, grex.common_name, grex.family, grex.name_status),
            ("Sophrolaeliocattleya Jewel Box 'Gem'", "Sophrolaeliocattleya", "Jewel Box 'Gem'", False, "kept", orchids, "genus"),
        )
        self.assertEqual(
            (species.full_name, species.botanical_name, species.cultivar, species.is_hybrid, species.powo_id),
            ("× Fatshedera lizei", "× Fatshedera lizei", "", True, "77-1"),
        )
        self.assertEqual((twin.full_name, twin.botanical_name, twin.cultivar), ("× Brassocattleya 'Maikai'", "Brassocattleya", "'Maikai'"))
        self.assertEqual((fine.full_name, fine.botanical_name, fine.is_hybrid), ("Citrus × junos", "Citrus × junos", True))


@override_settings(DATA_DIR=KEW_FOLDER)
class NameReviewTests(TestCase):
    """Every name already recorded is checked against Kew, and little is changed."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        build_sample_checklist()

    @classmethod
    def setUpTestData(cls):
        aroids = Family.objects.create(name="Araceae", group="monocot")
        cls.palms = Family.objects.create(name="Arecaceae", group="monocot")

        def name(full, **more):
            parts = parse_name(full)
            taxon = Taxon.objects.create(
                full_name=parts["full_name"], botanical_name=parts["botanical_name"], cultivar=parts["cultivar"], **more
            )
            Plant.objects.create(accession=Accession.objects.create(taxon=taxon))
            return taxon

        # As a spreadsheet leaves a name: no author, no Kew ID, never checked.
        cls.accepted = name("Welwitschia mirabilis")
        cls.synonym = name("Welwitschia bainesii", family=cls.palms)
        cls.misspelt = name("Welwitschia mirablis")
        cls.unknown = name("Sphagnum palustre")
        cls.cultivar = name("Monstera 'Big Leaf'")
        cls.unplaced = name("Monstera ignota")
        # Details someone has already recorded, which differ from Kew's.
        cls.recorded = name(
            "Monstera deliciosa", author="Someone", native_range="A greenhouse", family=cls.palms, powo_id="1-1",
            name_status="matched",
        )
        cls.by_hand = name("Welwitschia mirabilis 'Kept'", name_status="manual")
        cls.nameless = Taxon.objects.create(full_name="Mystery plant")
        Plant.objects.create(accession=Accession.objects.create(taxon=cls.nameless))

    def details(self, taxon):
        taxon = Taxon.objects.select_related("family").get(pk=taxon.pk)
        return (taxon.name_status, taxon.author, taxon.powo_id, taxon.native_range, taxon.family.name if taxon.family else "")

    def run_command(self, *options):
        out = io.StringIO()
        call_command("check_names", *options, stdout=out)
        return out.getvalue()

    def test_without_save_it_reports_and_changes_nothing(self):
        before = {taxon.pk: self.details(taxon) for taxon in Taxon.objects.all()}
        told = self.run_command()
        self.assertEqual({taxon.pk: self.details(taxon) for taxon in Taxon.objects.all()}, before)
        self.assertEqual(Family.objects.count(), 2)
        self.assertIn("9 names checked against Kew's checklist (10 names, built 2026-12-03).", told)
        self.assertRegex(told, r"3  Matched\n +1  Genus matched, no species given\n +1  Synonym\n +3  No match found\n +1  Set by hand, so left alone")
        self.assertIn("author for 3, Kew ID for 2, native range for 2, family for 3.", told)
        # A family that differs from Kew's is pointed out, and that is all.
        self.assertIn("2 names are recorded in a different family from Kew's.", told)
        self.assertIn("  Monstera deliciosa: recorded in Arecaceae, Kew has Araceae", told)
        self.assertIn("Nothing was changed. Run it again with --save to record this.", told)

    def test_with_save_each_name_gets_its_status_and_only_its_blanks_are_filled(self):
        told = self.run_command("--save")
        self.assertIn("Recorded.", told)
        self.assertEqual(
            self.details(self.accepted),
            ("matched", "Hook.f.", "383591-1", "SW. Angola to NW. & WC. Namibia", "Welwitschiaceae"),
        )
        # A synonym keeps its name. Its author and Kew ID are its own; the range is the accepted name's.
        self.assertEqual(
            self.details(self.synonym),
            ("synonym", "(Hook.f.) Carrière", "383590-1", "SW. Angola to NW. & WC. Namibia", "Arecaceae"),
        )
        self.assertEqual(Taxon.objects.get(pk=self.synonym.pk).full_name, "Welwitschia bainesii")
        # Not found, however near a miss, and a name with no Latin part: marked, nothing filled.
        for taxon in (self.misspelt, self.unknown, self.nameless):
            self.assertEqual(self.details(taxon), ("unmatched", "", "", "", ""), taxon.full_name)
        # Only the genus of a cultivar is known: its family, and nothing about the plant.
        self.assertEqual(self.details(self.cultivar), ("genus", "", "", "", "Araceae"))
        # Known to Kew but not placed: recorded as found, as Add plant does.
        self.assertEqual(self.details(self.unplaced)[:2], ("matched", "Auct."))
        # What someone recorded is never replaced, and a name set by hand is not touched at all.
        self.assertEqual(self.details(self.recorded), ("matched", "Someone", "1-1", "A greenhouse", "Arecaceae"))
        self.assertEqual(self.details(self.by_hand), ("manual", "", "", "", ""))
        # A family new to the collection is made with its group.
        self.assertEqual(Family.objects.get(name="Welwitschiaceae").group, "gnetophyte")
        # A second run finds nothing more to fill in.
        self.assertIn("author for 0, Kew ID for 0, native range for 0, family for 0.", self.run_command("--save"))

    def test_the_plant_list_finds_the_names_to_look_at(self):
        self.client.force_login(user_with("worker"))

        def found(**params):
            page = self.client.get(reverse("plant_list"), params)
            return {plant.accession.taxon.full_name for plant in page.context["page"].object_list}

        self.assertEqual(found(missing="synonym"), set())
        self.run_command("--save")
        self.assertEqual(found(missing="synonym"), {"Welwitschia bainesii"})
        self.assertEqual(found(missing="unmatched"), {"Welwitschia mirablis", "Sphagnum palustre", "Mystery plant"})
        page = self.client.get(reverse("plant_list"))
        self.assertContains(page, "Name is a synonym")
        self.assertContains(page, "Name not found at Kew")

    def test_without_the_checklist_the_command_says_so(self):
        from django.core.management.base import CommandError
        with override_settings(DATA_DIR=EMPTY_FOLDER), self.assertRaisesMessage(CommandError, "Run build_names first"):
            self.run_command()


class SetYearTests(TestCase):
    """An imported accession that says nothing of its year is moved to a year chosen for it."""

    @classmethod
    def setUpTestData(cls):
        from datetime import date
        Subcollection.objects.create(name="Big house", prefix="BH")
        Subcollection.objects.create(name="Own", prefix="LR")
        taxon = Taxon.objects.create(full_name="Carica papaya")
        cls.now = timezone.localdate().year

        def plant(old, prefix="BH", year=None, plants=1, **more):
            details = {key: more.pop(key) for key in ("extra", "label_exported_on") if key in more}
            accession = Accession.objects.create(taxon=taxon, prefix=prefix, year=year or cls.now, **more)
            made = [Plant.objects.create(accession=accession, legacy_number=old, **details) for _ in range(plants)]
            return made[0]

        # In the order the import numbered them. These two say nothing of their year.
        cls.bare = plant("663", plants=2)
        cls.also_bare = plant("664")
        # These do: an old number that names it, a date, and a year alone in the date column.
        cls.numbered = plant("2019-31", year=2019, serial=31)
        cls.dated = plant("88", year=2020, date_acquired=date(2020, 5, 1))
        cls.year_only = plant("90", year=2021, extra={"Date Acquired": "2021"})
        # Entered by hand this year, with no date: it is of this year.
        cls.by_hand = plant("")
        # Another part of the collection, and one whose label is already made.
        cls.other = plant("5", prefix="LR")
        cls.labelled = plant("700", label_exported_on=timezone.now())
        # 2014 already has a number in use.
        cls.early = plant("2014-3", year=2014, serial=3)

    def numbers(self):
        return {plant.legacy_number or "by hand": plant.number for plant in Plant.objects.order_by("created")}

    def run_command(self, *options):
        out = io.StringIO()
        call_command("set_year", *options, stdout=out)
        return out.getvalue()

    def test_without_save_it_reports_and_changes_nothing(self):
        before = self.numbers()
        told = self.run_command("2014", "--subcollection", "bh")
        self.assertEqual(self.numbers(), before)
        self.assertIn(f"2 accessions of Big house (3 plants) have no date acquired and no year of their own. They are numbered 2 in {self.now}.", told)
        self.assertIn("They would become BH2014-4 to BH2014-5.", told)
        self.assertIn("1 more has a label already made, and is left as it is.", told)
        self.assertIn("Nothing was changed. Run it again with --save", told)

    def test_with_save_only_accessions_with_no_year_of_their_own_move(self):
        before = self.numbers()
        told = self.run_command("2014", "--subcollection", "BH", "--save")
        self.assertIn("They are now BH2014-4 to BH2014-5.", told)
        after = self.numbers()
        # In their old order, after the number 2014 already had, and every plant with its accession.
        self.assertEqual(
            sorted(Plant.objects.filter(legacy_number="663").values_list("number", flat=True)), ["BH2014-4/A", "BH2014-4/B"],
        )
        self.assertEqual(after["664"], "BH2014-5/A")
        accession = Accession.objects.get(pk=self.bare.accession_id)
        self.assertEqual((accession.year, accession.serial, accession.number), (2014, 4, "BH2014-4"))
        # Everything else is exactly as it was.
        for old in ("2019-31", "88", "90", "by hand", "5", "700", "2014-3"):
            self.assertEqual(after[old], before[old], old)
        self.assertEqual(after["2019-31"], "BH2019-31/A")
        # It is a setting-up step: no renumbering is recorded, and a second run finds nothing.
        self.assertFalse(Event.objects.exists())
        self.assertEqual(Plant.objects.exclude(former_numbers="").count(), 0)
        self.assertIn("No accession of Big house lacks a year of its own.", self.run_command("2014", "--subcollection", "BH", "--save"))
        # A plant found by its new number, and one added now in 2014, gets the next number.
        self.assertEqual(Accession.next_serial(2014), 6)

    def test_an_unknown_subcollection_or_year_is_refused(self):
        from django.core.management.base import CommandError
        with self.assertRaisesMessage(CommandError, "no subcollection with the letters XX"):
            self.run_command("2014", "--subcollection", "XX")
        with self.assertRaisesMessage(CommandError, "year of four digits"):
            self.run_command("14", "--subcollection", "BH")


class ToDoTests(TestCase):
    """A job written on a plant, gathered into a list by place, copied out and then cleared."""

    @classmethod
    def setUpTestData(cls):
        taxon = Taxon.objects.create(full_name="Rheedia edulis", botanical_name="Rheedia edulis")
        other = Taxon.objects.create(full_name="Hoya 'Mathilde'", botanical_name="Hoya", cultivar="'Mathilde'")
        house = Location.objects.create(name="Greenhouse")
        cls.bench = Location.objects.create(name="Bench 3", parent=house)
        cls.patio = Location.objects.create(name="Patio")

        def plant(of, year, **more):
            return Plant.objects.create(accession=Accession.objects.create(taxon=of, year=year, prefix="LR"), **more)

        cls.weedy = plant(taxon, 2019, location=cls.bench)
        cls.thirsty = plant(other, 2018, location=cls.bench)
        cls.outside = plant(taxon, 2020, location=cls.patio)
        cls.nowhere = plant(other, 2021)
        cls.fine = plant(taxon, 2022, location=cls.patio)
        cls.manager = user_with("manager", "change_plant", "clear_todos")
        cls.worker = user_with("worker", "change_plant")
        cls.looker = user_with("looker")

    def write(self, plant, text):
        """Put a job in the To do box of the plant's Edit page, and save."""
        address = reverse("edit_plant", args=[plant.pk])
        form = self.client.get(address).context["form"]
        boxes = {name: "" if form.initial.get(name) is None else form.initial[name] for name in form.fields}
        return self.client.post(address, {**boxes, "todo": text}, follow=True)

    def todo(self, plant):
        return Plant.objects.get(pk=plant.pk).todo

    def fill(self):
        self.client.force_login(self.worker)
        self.write(self.weedy, "please remove pot weeds and trim dead branches")
        self.write(self.thirsty, "repot")
        self.write(self.outside, "stake it")
        self.write(self.nowhere, "find it a place")

    def test_a_number_in_the_list_has_room_for_a_finger(self):
        # On a phone a number is reached a little above and below its text (a.tap), and the
        # lines of the list stand apart enough (.taprow) that this stops short of the number
        # in the next line. Without the second, a tap on one number could open another plant.
        self.fill()
        page = self.client.get(reverse("todo_list"))
        self.assertContains(page, '<li class="taprow" style="margin-bottom:4px"><a class="tap" href=', count=4)
        self.assertContains(page, "a.tap { display: inline-block; padding: 11px 6px; margin: -11px -6px; }")
        self.assertContains(page, ".taprow { padding-top: 4px; padding-bottom: 4px; }")

    def test_a_job_is_written_on_the_plants_page_as_one_line(self):
        self.client.force_login(self.worker)
        # The plant's page, for someone who may edit, is Edit; the box is there.
        page = self.client.get(self.weedy.get_absolute_url(), follow=True)
        self.assertRedirects(page, reverse("edit_plant", args=[self.weedy.pk]))
        self.assertContains(page, 'name="todo"', count=1)
        page = self.write(self.weedy, "  please remove pot weeds\n\n and trim   dead branches ")
        self.assertEqual(self.todo(self.weedy), "please remove pot weeds and trim dead branches")
        self.assertContains(page, 'value="please remove pot weeds and trim dead branches"')
        self.assertContains(page, f"Saved {self.weedy.number}.")
        # Nothing else about the plant is touched, and nothing goes into its history.
        self.assertFalse(self.weedy.events.exists())
        # Emptying the box takes the job away.
        self.write(self.weedy, "   ")
        self.assertEqual(self.todo(self.weedy), "")
        # Someone who may not change plants can read a job and not write one.
        Plant.objects.filter(pk=self.weedy.pk).update(todo="water it")
        self.client.force_login(self.looker)
        page = self.client.get(self.weedy.get_absolute_url())
        self.assertContains(page, "water it")
        self.assertNotContains(page, 'name="todo"')
        self.assertEqual(self.client.post(reverse("edit_plant", args=[self.weedy.pk]), {"todo": "x"}).status_code, 403)
        self.assertEqual(self.todo(self.weedy), "water it")

    def test_the_list_is_by_place_and_by_number_within_each(self):
        self.fill()
        page = self.client.get(reverse("todo_list"))
        self.assertEqual(
            [(group["place"], group["plants"]) for group in page.context["groups"]],
            [
                ("Greenhouse > Bench 3", [self.thirsty, self.weedy]),
                ("Patio", [self.outside]),
                ("No location recorded", [self.nowhere]),
            ],
        )
        self.assertContains(page, f'{self.weedy.number}</a> (<i>Rheedia edulis</i>): please remove pot weeds and trim dead branches')
        # What is copied links to the address on the label, which needs no login.
        self.assertContains(page, f'data-label="{self.weedy.qr_url}">{self.weedy.number}</a>')
        # The same as plain lines, for pasting where there is no formatting.
        self.assertEqual(page.context["plain"].split("\n")[:3], [
            "Greenhouse > Bench 3",
            f"{self.thirsty.number} (Hoya 'Mathilde'): repot",
            f"{self.weedy.number} (Rheedia edulis): please remove pot weeds and trim dead branches",
        ])
        self.assertContains(page, "Copy the list")
        # It is in the top bar, and nobody is offered a way to tick a job off.
        self.assertContains(page, f'href="{reverse("todo_list")}" aria-current="page">To do</a>')
        self.assertNotContains(page, 'type="checkbox"')

    def test_names_are_those_printed_on_the_labels(self):
        taxon = Taxon.objects.create(
            full_name="Myrtillocactus geometrizans 'Fukurokuryuzinboku'", botanical_name="Myrtillocactus geometrizans",
            cultivar="'Fukurokuryuzinboku'", label_name="M. g. 'Fukurokuryuzinboku'",
        )
        short = Plant.objects.create(accession=Accession.objects.create(taxon=taxon, year=2023), todo="repot")
        Accession.objects.filter(pk=self.weedy.accession_id).update(id_qualifier="cf.")
        Plant.objects.filter(pk=self.weedy.pk).update(todo="weed it")
        self.client.force_login(self.worker)
        page = self.client.get(reverse("todo_list"))
        self.assertIn(f"{short.number} (M. g. 'Fukurokuryuzinboku'): repot", page.context["plain"])
        self.assertIn(f"{self.weedy.number} (Rheedia edulis (cf.)): weed it", page.context["plain"])
        for page in (page, self.client.get(reverse("todo_checklist"))):
            self.assertContains(page, "M. g. &#x27;Fukurokuryuzinboku&#x27;")
            self.assertNotContains(page, "Myrtillocactus")
            self.assertContains(page, '<i>Rheedia edulis</i> <span class="muted">(cf.)</span>')
        # Finished ones too.
        Plant.objects.filter(pk=short.pk).update(todo_done=timezone.now())
        self.assertNotContains(self.client.get(reverse("todo_list")), "Myrtillocactus")

    def test_only_a_manager_clears_the_list_and_only_what_the_page_showed(self):
        self.fill()
        page = self.client.get(reverse("todo_list"))
        self.assertNotContains(page, "Clear these")
        shown = {f"todo-{plant.pk}": plant.todo for group in page.context["groups"] for plant in group["plants"]}
        self.assertEqual(self.client.post(reverse("todo_list"), shown).status_code, 403)
        self.assertEqual(Plant.objects.exclude(todo="").count(), 4)

        self.client.force_login(self.manager)
        self.assertContains(self.client.get(reverse("todo_list")), "Clear these 4")
        # Since the page was opened: one job was reworded, and another plant was given one.
        Plant.objects.filter(pk=self.outside.pk).update(todo="stake it firmly")
        Plant.objects.filter(pk=self.fine.pk).update(todo="feed it")
        page = self.client.post(reverse("todo_list"), shown, follow=True)
        self.assertContains(page, "3 to-do items cleared.")
        self.assertEqual(
            {plant.pk: plant.todo for plant in Plant.objects.exclude(todo="")},
            {self.outside.pk: "stake it firmly", self.fine.pk: "feed it"},
        )
        # Wiped, and kept nowhere.
        self.assertFalse(Event.objects.exists())
        # With nothing left the page says so.
        Plant.objects.update(todo="")
        self.assertContains(self.client.get(reverse("todo_list")), "Nothing to do.")


@override_settings(TODO_LINK="a-secret-for-the-tests")
class ToDoChecklistTests(TestCase):
    """Jobs ticked off on a checklist, by people without a login who were given its address."""

    address = "/todo/a-secret-for-the-tests/"

    @classmethod
    def setUpTestData(cls):
        taxon = Taxon.objects.create(full_name="Rheedia edulis", botanical_name="Rheedia edulis")
        accession = Accession.objects.create(
            taxon=taxon, year=2019, prefix="LR", source=Source.objects.create(name="A private nursery"),
            notes="Bought at auction.",
        )
        bench = Location.objects.create(name="Bench 3", parent=Location.objects.create(name="Greenhouse"))
        cls.weedy = Plant.objects.create(
            accession=accession, location=bench, todo="remove pot weeds",
            value=Decimal("1234.56"), value_basis="assessed", notes="Scale on the stem.",
        )
        cls.weedy.events.create(date=timezone.localdate(), kind="note", note="Sprayed for scale.")
        cls.thirsty = Plant.objects.create(accession=accession, location=bench, todo="repot")
        cls.idle = Plant.objects.create(accession=accession, location=bench)
        cls.manager = user_with("manager", "change_plant", "clear_todos")
        cls.worker = user_with("worker", "change_plant")
        cls.looker = user_with("looker")

    def tick(self, plant, done=True, text=None, address=None):
        return self.client.post(address or self.address, {
            "plant": plant.pk, "todo": plant.todo if text is None else text, "done": "1" if done else "",
        }, follow=True)

    def done(self, plant):
        return Plant.objects.get(pk=plant.pk).todo_done

    def test_it_opens_without_a_login_for_whoever_has_the_address(self):
        page = self.client.get(self.address)
        self.assertContains(page, "Greenhouse &gt; Bench 3")
        self.assertContains(page, "remove pot weeds")
        self.assertContains(page, f'href="/p/{self.weedy.pk}"')
        self.assertContains(page, "0 of 2 done")
        self.assertNotContains(page, self.idle.number)
        self.assertContains(page, '<meta name="robots" content="noindex">')
        self.assertIn("no-store", page["Cache-Control"])
        self.assertNotContains(page, 'href="/collection/')  # it leads nowhere that needs a login
        self.assertEqual(self.client.get("/todo/some-other-address/").status_code, 404)
        self.assertEqual(self.client.post("/todo/some-other-address/", {"plant": self.weedy.pk}).status_code, 404)
        for nothing_set in ("/todo/a-secret-for-the-tests/", "/todo/%20/"):
            with override_settings(TODO_LINK=""):
                self.assertEqual(self.client.get(nothing_set).status_code, 404)

    def test_it_never_shows_a_value_or_anything_else_that_is_private(self):
        self.tick(self.weedy)
        pages = [self.client.get(self.address)]
        self.client.force_login(self.manager)  # nor to someone logged in
        pages += [self.client.get(self.address), self.client.get(reverse("todo_checklist"))]
        for page in pages:
            for private in ("1234", "1,234", "assessed", "private nursery", "auction", "Scale on", "Sprayed"):
                self.assertNotContains(page, private)
            # Nor is it there for the template to show by mistake.
            for group in page.context["groups"]:
                for job in group["jobs"]:
                    self.assertEqual(set(job), {"id", "number", "taxon", "qualifier", "text", "done", "link"})

    def test_a_tick_crosses_a_job_out_and_can_be_taken_back(self):
        page = self.tick(self.weedy)
        self.assertContains(page, "1 of 2 done")
        self.assertContains(page, 'role="checkbox" aria-checked="true"', count=1)
        first = self.done(self.weedy)
        self.assertIsNotNone(first)
        self.assertIsNone(self.done(self.thirsty))
        # Someone else with an older page ticks it too: it stays ticked, at the first time.
        self.tick(self.weedy)
        self.assertEqual(self.done(self.weedy), first)
        self.tick(self.weedy, done=False)
        self.assertIsNone(self.done(self.weedy))
        # Nothing is wiped, and nothing goes into the plant's history.
        self.assertEqual(Plant.objects.get(pk=self.weedy.pk).todo, "remove pot weeds")
        self.assertEqual(self.weedy.events.count(), 1)

    def test_only_the_job_that_was_shown_is_ticked(self):
        page = self.tick(self.weedy, text="water it")
        self.assertContains(page, "changed or cleared after you opened the page")
        self.assertIsNone(self.done(self.weedy))
        self.tick(self.idle, text="")
        self.assertIsNone(self.done(self.idle))
        self.assertEqual(self.client.post(self.address, {"plant": "nonsense", "done": "1"}).status_code, 404)

    def test_a_hidden_plant_is_listed_without_a_link(self):
        Plant.objects.filter(pk=self.weedy.pk).update(is_public=False)
        page = self.client.get(self.address)
        self.assertContains(page, "remove pot weeds")
        self.assertNotContains(page, f"/p/{self.weedy.pk}")
        self.assertContains(page, f"/p/{self.thirsty.pk}")

    def test_a_plant_in_a_hidden_place_is_listed_without_a_link(self):
        # Its job still wants doing, and whoever does it has to be told where: the place is named.
        Location.objects.filter(name="Greenhouse").update(is_public=False)
        page = self.client.get(self.address)
        self.assertContains(page, "remove pot weeds")
        self.assertContains(page, "Bench 3")
        self.assertNotContains(page, f"/p/{self.weedy.pk}")

    def test_rewording_a_job_makes_it_one_to_do_again(self):
        self.tick(self.weedy)
        self.client.force_login(self.worker)
        address = reverse("edit_plant", args=[self.weedy.pk])
        form = self.client.get(address).context["form"]
        boxes = {name: "" if form.initial.get(name) is None else form.initial[name] for name in form.fields}
        self.client.post(address, {**boxes, "todo": " remove  pot weeds "})  # the same words
        self.assertIsNotNone(self.done(self.weedy))
        self.assertContains(self.client.get(address), "Writing another job here replaces it.")
        self.client.post(address, {**boxes, "todo": "repot"})
        self.assertIsNone(self.done(self.weedy))

    def test_someone_logged_in_has_the_checklist_without_the_shared_address(self):
        mine = reverse("todo_checklist")
        self.assertEqual(self.client.get(mine).status_code, 302)
        self.client.force_login(self.looker)
        self.assertEqual(self.client.get(mine).status_code, 403)
        self.client.force_login(self.worker)
        with override_settings(TODO_LINK=""):
            self.tick(self.weedy, address=mine)
            self.assertNotContains(self.client.get(self.weedy.get_absolute_url(), follow=True), "People without a login can read this")
        self.assertIsNotNone(self.done(self.weedy))
        self.assertContains(self.client.get(self.weedy.get_absolute_url(), follow=True), "People without a login can read this")

    def test_only_a_manager_is_shown_the_address_to_share(self):
        self.client.force_login(self.worker)
        self.assertNotContains(self.client.get(reverse("todo_list")), self.address)
        self.client.force_login(self.manager)
        self.assertContains(self.client.get(reverse("todo_list")), f"http://testserver{self.address}")
        with override_settings(TODO_LINK=""):
            self.assertNotContains(self.client.get(reverse("todo_list")), "Anyone with this link")

    def test_clearing_the_finished_jobs_leaves_the_rest(self):
        self.tick(self.weedy)
        self.tick(self.thirsty)
        self.client.force_login(self.manager)
        page = self.client.get(reverse("todo_list"))
        self.assertContains(page, "Clear the 2 done")
        # Finished jobs are not copied again.
        self.assertEqual((page.context["groups"], page.context["plain"]), ([], ""))
        shown = {"finished": "1", **{f"todo-{plant.pk}": plant.todo for plant in page.context["finished"]}}
        # One of them was unticked after the page was opened.
        self.tick(self.thirsty, done=False)
        page = self.client.post(reverse("todo_list"), shown, follow=True)
        self.assertContains(page, "1 to-do item cleared.")
        left = Plant.objects.exclude(todo="")
        self.assertEqual(list(left), [self.thirsty])
        self.assertIsNone(self.done(self.weedy))


class UnknownStatusTests(TestCase):
    """A plant on the books that nobody has seen is not counted as in the collection."""

    @classmethod
    def setUpTestData(cls):
        cls.plant = Plant.objects.create(
            accession=Accession.objects.create(taxon=Taxon.objects.create(full_name="Carica papaya")), status="unknown",
        )
        cls.checker = user_with("checker", "add_event")

    def test_it_is_left_out_until_asked_for_and_an_ordinary_check_makes_it_alive(self):
        self.client.force_login(self.checker)
        self.assertFalse(self.plant.in_collection)
        self.assertEqual(list(self.client.get(reverse("plant_list")).context["page"].object_list), [])
        self.assertEqual(list(self.client.get(reverse("plant_list"), {"status": "unknown"}).context["page"].object_list), [self.plant])
        # Its own page says so. Seen at a check, it is alive.
        page = self.client.get(self.plant.get_absolute_url())
        self.assertContains(page, '<span class="tag gone">Unknown</span>')
        self.client.post(reverse("plant_check", args=[self.plant.pk]), {"result": "present"})
        plant = Plant.objects.get(pk=self.plant.pk)
        self.assertEqual((plant.status, plant.last_check_result), ("alive", "present"))
        self.assertTrue(plant.in_collection)


class FirstInventoryTests(TestCase):
    """TEMPORARY, with first_inventory.py: finding plants by the old number on their tag."""

    @classmethod
    def setUpTestData(cls):
        cls.big = Subcollection.objects.create(name="Big house", prefix="BH")
        cls.own = Subcollection.objects.create(name="Own", prefix="LR")
        cls.bench = Location.objects.create(name="Bench 1")
        cls.patio = Location.objects.create(name="Patio")
        taxon = Taxon.objects.create(full_name="Carica papaya")

        def plant(old, prefix="BH", **more):
            return Plant.objects.create(
                accession=Accession.objects.create(taxon=taxon, prefix=prefix), legacy_number=old, **more
            )

        cls.unplaced = plant("663")
        cls.hyphened = plant("2019-142", location=cls.bench)
        cls.twin_a, cls.twin_b = plant("88"), plant("88", location=cls.patio)
        cls.lettered = plant("R2019-5")
        cls.seen = plant("7", last_checked=timezone.localdate(), last_check_result="present")
        cls.other = plant("663", prefix="LR")   # the same old number in another part: never this page's
        cls.counter = user_with("counter", "add_event", "change_plant")

    def setUp(self):
        self.client.force_login(self.counter)
        self.url = reverse("first_inventory")

    def send(self, **data):
        return self.client.post(self.url, data, follow=True)

    def state(self, plant):
        plant = Plant.objects.get(pk=plant.pk)
        return (plant.location, plant.last_check_result, plant.status)

    def log(self, page):
        return page.context["log"]

    def test_starting_sets_the_status_of_plants_never_checked_to_unknown(self):
        page = self.client.get(self.url)
        # The empty box says how a number with a hyphen is typed on keys that have none.
        self.assertContains(page, 'placeholder="201930 for 2019-30"')
        # The bigger part of the collection is the one offered until another is chosen.
        self.assertEqual(page.context["part"], self.big)
        self.assertContains(page, "<strong>5</strong> plants of Big house are down as alive and have never been checked")
        page = self.send(start="1")
        self.assertContains(page, "The status of 5 plants of Big house that have never been checked is now Unknown.")
        for plant in (self.unplaced, self.hyphened, self.twin_a, self.twin_b, self.lettered):
            self.assertEqual(self.state(plant)[2], "unknown")
        # One already seen stays alive, and so does another part's plant.
        self.assertEqual(self.state(self.seen)[2], "alive")
        self.assertEqual(self.state(self.other)[2], "alive")
        self.assertNotContains(page, 'name="start"')
        self.assertContains(page, "5 not found yet")
        # Labels are for plants that are alive, so none is asked for a plant not found yet.
        labels = self.client.get(reverse("labels"), {"sub": str(self.big.pk)}, follow=True)
        self.assertEqual((labels.context["needing"], labels.context["living"]), (1, 1))
        # Nor is it in the plant list until it is asked for.
        listed = self.client.get(reverse("plant_list"), {"sub": str(self.big.pk)}).context["page"].object_list
        self.assertEqual(list(listed), [self.seen])
        unknown = self.client.get(reverse("plant_list"), {"sub": str(self.big.pk), "status": "unknown"})
        self.assertEqual(len(unknown.context["page"].object_list), 5)

    def test_a_number_typed_records_the_plant_as_present_there_and_needing_a_label(self):
        self.send(start="1")
        # Nothing is recorded until the place is chosen.
        page = self.send(old="663")
        self.assertContains(page, "Choose where you are first")
        self.assertEqual(self.state(self.unplaced), (None, "", "unknown"))

        self.send(place=str(self.bench.pk))
        page = self.send(old="663")
        self.assertEqual(self.state(self.unplaced), (self.bench, "present", "alive"))
        self.assertIsNone(Plant.objects.get(pk=self.unplaced.pk).label_exported_on)
        self.assertEqual(self.state(self.other)[:2], (None, ""))
        entry = self.log(page)[0]
        self.assertEqual((entry["kind"], entry["old"], entry["name"], entry["place"]), ("found", "663", "Carica papaya", "Bench 1"))
        # Counted with the one seen before the inventory began, which needs a label too.
        self.assertContains(page, "<strong>2</strong> found and waiting for a label; 4 not found yet, of 6 plants in Big house")
        event = self.unplaced.events.get()
        self.assertEqual((event.kind, event.result, event.user), ("check", "present", self.counter))
        self.assertIn("first inventory", event.note)
        # The same tag typed again changes nothing more.
        page = self.send(old=" 663 ")
        self.assertEqual(self.unplaced.events.count(), 1)
        self.assertEqual(self.log(page)[0]["note"], "Already recorded here today.")

    def test_digits_alone_find_a_number_with_a_hyphen_and_a_plant_elsewhere_is_moved(self):
        self.send(place=str(self.patio.pk))
        page = self.send(old="2019142")
        self.assertEqual(self.state(self.hyphened), (self.patio, "wrong_location", "alive"))
        self.assertEqual(self.log(page)[0]["note"], "Moved from Bench 1.")
        self.assertIn("Moved from Bench 1 to Patio.", self.hyphened.events.get().note)
        # Typed in full, with its letter, in any case: found exactly.
        self.send(old="r2019-5")
        self.assertEqual(self.state(self.lettered)[:2], (self.patio, "present"))

    def test_a_number_on_several_plants_asks_which_and_one_on_none_says_so(self):
        self.send(place=str(self.bench.pk))
        page = self.send(old="88")
        entry = self.log(page)[0]
        self.assertEqual((entry["kind"], {choice["plant"] for choice in entry["choices"]}),
                         ("choose", {str(self.twin_a.pk), str(self.twin_b.pk)}))
        self.assertEqual(self.state(self.twin_a)[1], "")
        page = self.send(plant=str(self.twin_b.pk))
        self.assertEqual(self.state(self.twin_b)[:2], (self.bench, "wrong_location"))
        self.assertEqual([entry["kind"] for entry in self.log(page)], ["found"])   # the question is gone
        self.assertEqual(self.state(self.twin_a)[1], "")
        # A plant of another part cannot be reached by its id either.
        self.send(plant=str(self.other.pk))
        self.assertEqual(self.state(self.other)[:2], (None, ""))

        page = self.send(old="9999")
        self.assertContains(page, "No plant in Big house has the old number <strong>9999</strong>")
        # Digits alone match digits: 20195 is the number with a letter in front, and no other.
        self.send(old="20195")
        self.assertEqual(self.state(self.lettered)[:2], (self.bench, "present"))

    def test_undo_puts_the_plant_back_as_it_was(self):
        self.send(start="1")
        self.send(place=str(self.patio.pk))
        page = self.send(old="2019142")
        page = self.send(undo=str(self.log(page)[0]["id"]))
        self.assertEqual(self.state(self.hyphened), (self.bench, "", "unknown"))
        self.assertIsNone(Plant.objects.get(pk=self.hyphened.pk).last_checked)
        self.assertFalse(self.hyphened.events.exists())
        self.assertEqual(self.log(page)[0]["kind"], "undone")
        self.assertNotContains(page, 'name="undo"')

    def test_a_job_can_be_written_on_the_plant_just_found(self):
        self.send(place=str(self.bench.pk))
        page = self.send(old="663")
        entry = self.log(page)[0]
        self.assertContains(page, 'placeholder="To do for this plant, if anything"', count=1)
        page = self.send(todo=str(entry["id"]), text="  remove pot weeds\n and trim dead branches ")
        self.assertEqual(Plant.objects.get(pk=self.unplaced.pk).todo, "remove pot weeds and trim dead branches")
        self.assertContains(page, 'value="remove pot weeds and trim dead branches"')
        # The next plant found has the box; the one before shows what was written.
        page = self.send(old="2019142")
        self.assertContains(page, 'placeholder="To do for this plant, if anything"', count=1)
        self.assertContains(page, "To do: remove pot weeds and trim dead branches")
        # It is on the To do list, under the place the plant was found in.
        todo = self.client.get(reverse("todo_list"))
        self.assertEqual([(group["place"], group["plants"]) for group in todo.context["groups"]], [("Bench 1", [self.unplaced])])
        # Undoing the find takes the job away with it, as the plant is put back as it was.
        self.send(undo=str(entry["id"]))
        self.assertEqual(Plant.objects.get(pk=self.unplaced.pk).todo, "")
        # A job cannot be written on another part's plant by naming an entry that is not one.
        self.send(todo="999", text="nothing")
        self.assertFalse(Plant.objects.exclude(todo="").exists())

    def test_the_page_answers_a_script_with_just_the_log(self):
        self.send(place=str(self.bench.pk))
        answer = self.client.post(self.url, {"old": "663"}, headers={"X-Requested-With": "fetch"})
        self.assertEqual(answer.status_code, 200)
        self.assertIn("<strong>663</strong> is <strong>Carica papaya</strong>", answer.json()["log"])
        self.assertEqual(self.state(self.unplaced)[:2], (self.bench, "present"))

    def with_list(self):
        """A list of old numbers that Talisia was never given, beside the database."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        Path(folder.name, "old-numbers-LR.csv").write_text(
            "Acession,ScientificName,CommonName,Family,DateAcquired,AcquiredFrom,Value,Notes,Status\n"
            "453,Carica papaya,papaya,Caricaceae,03/26/2019,Fruit Nursery,$25.00,from seed,given away\n"
            "500,Talisia princeps,,Sapindaceae,05/01/2020,A Friend,$10.00,,given away\n"
        )
        settings = override_settings(DATA_DIR=Path(folder.name))
        settings.enable()
        self.addCleanup(settings.disable)
        self.client.force_login(user_with(
            "filler", "add_event", "change_plant", "change_accession", "view_values", "add_plant",
        ))
        self.send(place=str(self.bench.pk))

    def test_a_number_from_a_list_asks_which_plant_of_that_name_it_is(self):
        self.with_list()
        page = self.send(old="lr 453")
        entry = self.log(page)[0]
        self.assertEqual((entry["kind"], entry["old"], entry["name"]), ("listed", "LR453", "Carica papaya"))
        self.assertContains(page, "on the list of old numbers: acquired")
        self.assertContains(page, "from Fruit Nursery, $25.00")
        # The plants of that name in this part are offered, and none of another part.
        offered = {choice["plant"] for choice in entry["choices"]}
        self.assertIn(str(self.unplaced.pk), offered)
        self.assertNotIn(str(self.other.pk), offered)
        self.assertEqual(self.state(self.unplaced), (None, "", "alive"))  # nothing is recorded by asking

        page = self.send(plant=str(self.unplaced.pk))
        self.assertEqual([each["kind"] for each in self.log(page)], ["found"])
        self.assertEqual(self.state(self.unplaced)[:2], (self.bench, "present"))
        # Its details are not written for it. Edit opens with them in the blanks, to be checked and saved.
        fills = self.log(page)[0]["fills"]
        self.assertEqual([each["old"] for each in fills], ["LR453"])
        self.assertContains(page, "Fill in from LR453")
        edit = self.client.get(fills[0]["href"])
        self.assertContains(edit, "Filled in from the list of old numbers, as LR453")
        initial = edit.context["form"].initial
        self.assertEqual(
            (str(initial["date_acquired"]), initial["source"], initial["value"], initial["value_basis"]),
            ("2019-03-26", "Fruit Nursery", Decimal("25.00"), "purchase"),
        )
        # The number it was found under stays; the list's number goes in the notes.
        self.assertEqual((initial["legacy_number"], initial["notes"]), ("663", "Also carried the old number LR453."))
        self.assertEqual(edit.context["next"], self.url)
        plant = Plant.objects.get(pk=self.unplaced.pk)
        self.assertEqual((plant.accession.date_acquired, plant.value, plant.notes), (None, None, ""))

    def test_what_is_already_recorded_is_not_replaced_from_a_list(self):
        self.with_list()
        self.unplaced.accession.source = Source.objects.create(name="Somewhere else")
        self.unplaced.accession.save()
        Plant.objects.filter(pk=self.unplaced.pk).update(value=Decimal("5"), legacy_number="")
        self.send(old="LR453")
        page = self.send(plant=str(self.unplaced.pk))
        initial = self.client.get(self.log(page)[0]["fills"][0]["href"]).context["form"].initial
        self.assertEqual((initial["source"], initial["value"]), ("Somewhere else", Decimal("5")))
        self.assertEqual((str(initial["date_acquired"]), initial["legacy_number"], initial["notes"]), ("2019-03-26", "LR453", ""))

    def test_a_number_from_a_list_with_no_plant_of_its_name_is_added_at_one_press(self):
        self.with_list()
        page = self.send(old="LR500")
        entry = self.log(page)[0]
        self.assertEqual((entry["kind"], entry["choices"]), ("listed", []))
        self.assertContains(page, "none of that name is in Big house")
        self.assertContains(page, 'name="add" value="LR500">Add it as a new plant</button>')
        before = Plant.objects.count()

        answer = self.client.post(self.url, {"add": "LR500"}, headers={"X-Requested-With": "fetch"}).json()
        self.assertEqual(answer["go"], "")  # the page is not left
        self.assertIn("Added from the list: acquired May 1, 2020, from A Friend, $10.00.", answer["log"])
        plant = Plant.objects.get(legacy_number="LR500")
        accession = plant.accession
        self.assertEqual(
            (accession.taxon.full_name, accession.taxon.family.name, accession.source.name, str(accession.date_acquired), accession.year),
            ("Talisia princeps", "Sapindaceae", "A Friend", "2020-05-01", 2020),
        )
        self.assertEqual((plant.value, plant.value_basis, plant.subcollection), (Decimal("10.00"), "purchase", self.big))
        # It is recorded as found here, like any other, and needs a label.
        self.assertEqual(self.state(plant), (self.bench, "present", "alive"))
        self.assertIsNone(plant.label_exported_on)
        self.assertEqual(plant.events.count(), 1)
        # Pressed twice, or typed again, it is the plant already added.
        self.send(add="LR500")
        self.assertEqual(self.log(self.send(old="LR500"))[0]["kind"], "found")
        self.assertEqual(Plant.objects.count(), before + 1)

    def test_undo_takes_back_a_plant_added_from_a_list(self):
        self.with_list()
        self.send(old="LR500")
        entry = self.log(self.send(add="LR500"))[0]
        page = self.send(undo=str(entry["id"]))
        self.assertEqual(self.log(page)[0]["kind"], "undone")
        self.assertFalse(Plant.objects.filter(legacy_number="LR500").exists())
        self.assertFalse(Taxon.objects.filter(full_name="Talisia princeps").exists())
        self.assertFalse(Accession.objects.filter(plants=None).exists())
        # One that has had more done with it since is kept.
        self.send(old="LR500")
        entry = self.log(self.send(add="LR500"))[0]
        Plant.objects.filter(legacy_number="LR500").update(label_exported_on=timezone.now())
        page = self.send(undo=str(entry["id"]))
        self.assertContains(page, "It is kept: more has been recorded for it since it was added.")
        self.assertTrue(Plant.objects.filter(legacy_number="LR500").exists())

    def test_a_plant_added_from_a_list_can_be_photographed_where_it_stands(self):
        self.with_list()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        media = override_settings(MEDIA_ROOT=Path(folder.name))
        media.enable()
        self.addCleanup(media.disable)
        self.send(old="LR500")
        page = self.send(add="LR500")
        entry = self.log(page)[0]
        plant = Plant.objects.get(legacy_number="LR500")
        # Only for someone who may add photos. (The button is the one thing named "photos".)
        self.assertNotContains(page, 'name="photos"')
        self.assertEqual(self.client.post(self.url, {"photo": entry["id"], "photos": camera_photo()}).status_code, 403)
        User.objects.get(username="filler").user_permissions.add(Permission.objects.get(codename="add_photo"))
        page = self.client.get(self.url)
        self.assertContains(page, f'<input type="hidden" name="photo" value="{entry["id"]}">')
        self.assertContains(page, 'capture="environment"')  # the button opens the camera
        # The photo is sent without leaving the page, and saved as on the plant's own page.
        answer = self.client.post(
            self.url, {"photo": entry["id"], "photos": camera_photo(taken=None), "taken": "2019-03-02"},
            headers={"X-Requested-With": "fetch"},
        ).json()
        self.assertIn("1 photo added.", answer["log"])
        photo = plant.photos.get()
        self.assertEqual((photo.added_by.username, str(photo.date), photo.is_public), ("filler", "2019-03-02", True))
        self.assertEqual((photo.width, photo.height), (2000, 1500))
        self.assertContains(self.send(photo=entry["id"], photos=camera_photo()), "2 photos added.")
        # A file that is no picture is not added, and the entry says why.
        notes = SimpleUploadedFile("notes.jpg", b"not a picture", content_type="image/jpeg")
        self.assertContains(self.send(photo=entry["id"], photos=notes), "Not added. That file could not be opened as a picture.")
        self.assertEqual(plant.photos.count(), 2)
        # Undo keeps a plant that has a photo, and it can still be photographed.
        page = self.send(undo=str(entry["id"]))
        self.assertContains(page, "It is kept: more has been recorded for it since it was added.")
        self.assertContains(page, 'name="photos"')
        # A plant that was found, not added, has no such button, and nor has an earlier entry.
        page = self.send(old="663")
        self.assertEqual([each["kind"] for each in self.log(page)[:2]], ["found", "found"])
        self.assertNotContains(page, 'name="photos"')
        self.assertContains(page, "2 photos added.")
        self.send(photo=self.log(page)[0]["id"])  # sent with no picture: nothing happens
        self.assertEqual(Photo.objects.count(), 2)

    def test_a_plant_of_the_name_is_asked_about_and_can_be_passed_over(self):
        self.with_list()
        # One of another part that was acquired the same day is offered too, and first.
        Accession.objects.filter(pk=self.other.accession_id).update(date_acquired=date(2019, 3, 26))
        page = self.send(old="LR453")
        entry = self.log(page)[0]
        self.assertEqual(entry["choices"][0]["plant"], str(self.other.pk))
        self.assertContains(page, "None of these: add it as a new plant")
        self.send(add="LR453")
        plant = Plant.objects.get(legacy_number="LR453")
        self.assertEqual((plant.notes, plant.accession.taxon.full_name), ("from seed", "Carica papaya"))

    def test_a_row_is_added_only_when_offered_and_by_those_who_may(self):
        self.with_list()
        self.send(add="LR500")  # nothing has asked about it
        self.assertFalse(Plant.objects.filter(legacy_number="LR500").exists())
        self.client.force_login(self.counter)  # may count plants, and not add them
        self.send(place=str(self.bench.pk))
        self.assertNotContains(self.send(old="LR500"), 'name="add"')
        self.assertEqual(self.client.post(self.url, {"add": "LR500"}).status_code, 403)

    def test_a_species_spelled_a_letter_off_is_still_offered(self):
        self.with_list()
        taxon = Taxon.objects.create(full_name="Talisia princep")
        plant = Plant.objects.create(accession=Accession.objects.create(taxon=taxon, prefix="BH"))
        self.assertEqual([each["plant"] for each in self.log(self.send(old="LR500"))[0]["choices"]], [str(plant.pk)])

    def test_a_row_add_a_plant_would_refuse_opens_it_instead(self):
        self.with_list()
        self.send(old="LR500")
        with mock.patch("collection.first_inventory.add_from", return_value=None):
            answer = self.client.post(self.url, {"add": "LR500"}, headers={"X-Requested-With": "fetch"}).json()
        add = self.client.get(answer["go"])
        self.assertContains(add, "Filled in from the list of old numbers, as LR500")
        # What a list says is to be checked, so the name's boxes are never folded away here.
        self.assertContains(add, '<details class="panel foldable" open>')
        initial = add.context["form"].initial
        self.assertEqual(
            (initial["full_name"], initial["source"], str(initial["date_acquired"]), initial["value"], initial["legacy_number"]),
            ("Talisia princeps", "A Friend", "2020-05-01", Decimal("10.00"), "LR500"),
        )
        # It opens for the place being walked and the part of the collection being counted.
        self.assertEqual((initial["location"], initial["subcollection"]), (self.bench.pk, self.big.pk))

    def test_a_number_with_letters_finds_a_plant_of_another_part(self):
        self.with_list()
        taxon = Taxon.objects.get(full_name="Carica papaya")
        mine = Plant.objects.create(accession=Accession.objects.create(taxon=taxon, prefix="LR"), legacy_number="LR 453")
        page = self.send(old="lr453")
        # The plant that carries the number is the one meant, whatever a list says.
        self.assertEqual(self.log(page)[0]["kind"], "found")
        self.assertEqual(self.state(mine)[:2], (self.bench, "present"))
        self.assertContains(page, "It is on the list of old numbers")
        self.assertContains(page, "Fill in from LR453")
        # Digits alone are never another part's: 663 is this part's 663.
        self.assertEqual(self.state(self.other), (None, "", "alive"))
        page = self.send(old="LR9999")
        self.assertContains(page, "No plant has the old number <strong>LR9999</strong>, and it is on no list of old numbers.")

    def test_a_plant_found_by_its_own_number_is_offered_the_list_rows_of_its_species(self):
        self.with_list()
        page = self.send(old="663")
        entry = self.log(page)[0]
        # It was found as usual. The list has one plant of its name, whose details Edit can take.
        self.assertEqual((entry["kind"], [each["old"] for each in entry["fills"]]), ("found", ["LR453"]))
        self.assertContains(page, "The list of old numbers has a plant of this name.")
        self.assertContains(page, "LR453 · Carica papaya · acquired March 26, 2019, from Fruit Nursery, $25.00")
        initial = self.client.get(entry["fills"][0]["href"]).context["form"].initial
        self.assertEqual((str(initial["date_acquired"]), initial["legacy_number"]), ("2019-03-26", "663"))
        # Once a plant carries a row's number, as a note of a second one, the row is nobody else's.
        Plant.objects.filter(pk=self.unplaced.pk).update(notes="Also carried the old number LR453.")
        self.assertNotIn("fills", self.log(self.send(old="2019142"))[0])
        Plant.objects.filter(pk=self.unplaced.pk).update(notes="", legacy_number="LR 453")
        self.assertNotIn("fills", self.log(self.send(old="7"))[0])
        # A plant with nothing missing is offered nothing.
        Plant.objects.filter(pk=self.unplaced.pk).update(legacy_number="663", value=Decimal("5"))
        Accession.objects.filter(pk=self.unplaced.accession_id).update(
            date_acquired=timezone.localdate(), source=Source.objects.create(name="Somewhere else"),
        )
        self.assertNotIn("fills", self.log(self.send(old="663"))[0])
        # Nor is one whose date nobody has a record of: that is not a date still to be found.
        Accession.objects.filter(pk=self.unplaced.accession_id).update(date_acquired=None, date_unknown=True)
        self.assertNotIn("fills", self.log(self.send(old="663"))[0])
        Accession.objects.filter(pk=self.unplaced.accession_id).update(date_unknown=False)
        self.assertIn("fills", self.log(self.send(old="663"))[0])

    def test_a_name_on_a_list_asks_before_adding(self):
        self.with_list()
        # Spelled a letter off, as a name typed on a phone often is.
        answer = self.client.post(self.url, {"old": "Talisia pinceps"}, headers={"X-Requested-With": "fetch"})
        self.assertEqual(answer.json()["go"], "")
        self.assertIn("Add it as LR500 · Talisia princeps · acquired May 1, 2020, from A Friend, $10.00", answer.json()["log"])
        entry = self.client.get(self.url).context["log"][0]
        self.assertEqual((entry["kind"], entry["add"]), ("named", reverse("add_plant") + "?name=Talisia+pinceps"))
        # A plant of the name acquired the same day may be this one, under another number.
        taxon = Taxon.objects.create(full_name="Talisia princeps")
        twin = Plant.objects.create(accession=Accession.objects.create(taxon=taxon, prefix="LR", date_acquired=date(2020, 5, 1)))
        entry = self.log(self.send(add="LR500"))[0]
        self.assertEqual((entry["kind"], [each["plant"] for each in entry["choices"]]), ("listed", [str(twin.pk)]))
        self.assertEqual(self.log(self.send(add="LR500"))[0]["kind"], "found")
        self.assertTrue(Plant.objects.filter(legacy_number="LR500", location=self.bench, subcollection=self.big).exists())
        # A row whose number a plant carries is that plant, and is not offered again.
        page = self.client.post(self.url, {"old": "Talisia princeps"})
        self.assertRedirects(page, reverse("add_plant") + "?name=Talisia+princeps", fetch_redirect_response=False)
        # A genus alone is not looked for.
        page = self.client.post(self.url, {"old": "Carica"})
        self.assertRedirects(page, reverse("add_plant") + "?name=Carica", fetch_redirect_response=False)

    def test_a_name_typed_opens_add_a_plant(self):
        self.with_list()
        page = self.client.post(self.url, {"old": "Hoya carnosa"})
        self.assertRedirects(page, reverse("add_plant") + "?name=Hoya+carnosa", fetch_redirect_response=False)
        initial = self.client.get(page["Location"]).context["form"].initial
        self.assertEqual((initial["full_name"], initial["location"], initial["subcollection"]), ("Hoya carnosa", self.bench.pk, self.big.pk))
        # A script is told where to go.
        answer = self.client.post(self.url, {"old": "Hoya carnosa 'Krimson Queen'"}, headers={"X-Requested-With": "fetch"})
        self.assertEqual(answer.json()["go"], reverse("add_plant") + "?name=Hoya+carnosa+%27Krimson+Queen%27")
        self.assertEqual(self.client.post(self.url, {"old": "663"}, headers={"X-Requested-With": "fetch"}).json()["go"], "")
        self.assertFalse(Plant.objects.filter(accession__taxon__full_name__startswith="Hoya").exists())

    def test_without_a_list_a_number_with_letters_is_only_looked_for_on_plants(self):
        folder = tempfile.TemporaryDirectory()  # a data folder with no list in it, whatever this computer's has
        self.addCleanup(folder.cleanup)
        settings = override_settings(DATA_DIR=Path(folder.name))
        settings.enable()
        self.addCleanup(settings.disable)
        self.send(place=str(self.bench.pk))
        page = self.send(old="LR453")
        self.assertContains(page, "No plant has the old number <strong>LR453</strong>")
        self.assertContains(self.client.get(self.url), 'id="keys"')

    def test_it_is_reached_from_the_check_page_by_those_who_may_use_it(self):
        self.assertContains(self.client.get(reverse("check")), reverse("first_inventory"))
        self.client.force_login(user_with("looker"))
        self.assertNotContains(self.client.get(reverse("check")), reverse("first_inventory"))
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertEqual(self.client.post(self.url, {"start": "1"}).status_code, 403)
        self.assertEqual(self.state(self.unplaced)[2], "alive")


class MissingDetailsTests(TestCase):
    """The plant list can show the plants that lack a given detail."""

    @classmethod
    def setUpTestData(cls):
        family = Family.objects.create(name="Caricaceae", group="eudicot")
        full = Taxon.objects.create(full_name="Carica papaya", family=family, common_name="papaya", native_range="Mexico")
        bare = Taxon.objects.create(full_name="Unknown fern")
        bench = Location.objects.create(name="Bench 1")
        source = Source.objects.create(name="A nursery")
        from datetime import date
        cls.complete = Plant.objects.create(
            accession=Accession.objects.create(year=2027, taxon=full, date_acquired=date(2027, 1, 2), source=source),
            location=bench, value=Decimal("12.50"),
        )
        cls.sparse = Plant.objects.create(accession=Accession.objects.create(year=2027, taxon=bare))
        Photo.objects.create(plant=cls.complete, image="plants/x.jpg", small="plants/x-small.jpg")
        cls.manager = user_with("manager", "view_values")
        cls.worker = user_with("worker")

    def found(self, **params):
        return list(self.client.get(reverse("plant_list"), params).context["page"].object_list)

    def test_each_kind_of_gap_finds_the_plant_that_has_it(self):
        self.client.force_login(self.manager)
        self.assertEqual(self.found(), [self.complete, self.sparse])
        for gap in ("location", "value", "date", "source", "family", "common_name", "native_range", "photo"):
            self.assertEqual(self.found(missing=gap), [self.sparse], gap)
        # Combined with the other filters, and ignored when it is not a known gap.
        self.assertEqual(self.found(missing="value", q="papaya"), [])
        self.assertEqual(self.found(missing="nonsense"), [self.complete, self.sparse])
        # The filter for dates that were only the day of entry has done its work and is gone.
        self.assertEqual(self.found(missing="entered"), [self.complete, self.sparse])
        self.assertNotContains(self.client.get(reverse("plant_list")), "day it was entered")

    def test_the_choice_is_offered_and_remembered_on_the_page(self):
        self.client.force_login(self.manager)
        page = self.client.get(reverse("plant_list"), {"missing": "value"})
        self.assertContains(page, '<option value="value" selected>No value</option>', html=True)
        self.assertContains(page, "1 plant")
        # The CSV and label downloads follow the same filter.
        rows = self.client.get(reverse("plant_list"), {"missing": "value", "format": "csv"}).content.decode("utf-8-sig")
        self.assertEqual(len(rows.strip().splitlines()), 2)

    def test_the_list_counts_its_accessions_and_families(self):
        self.client.force_login(self.manager)
        Plant.objects.create(accession=self.complete.accession)  # a second plant of one accession
        other = Taxon.objects.create(full_name="Vasconcellea pubescens", family=Family.objects.get(name="Caricaceae"))
        Plant.objects.create(accession=Accession.objects.create(year=2027, taxon=other))
        page = self.client.get(reverse("plant_list"))
        # Four plants in three accessions; two names share the one family, and one has none.
        self.assertEqual((page.context["total"], page.context["accessions"], page.context["family_count"]), (4, 3, 1))
        self.assertContains(page, "· 3 accessions · 1 family")
        # The counts follow the filters, and are left out when nothing matches.
        page = self.client.get(reverse("plant_list"), {"q": "papaya"})
        self.assertContains(page, "· 1 accession · 1 family")
        page = self.client.get(reverse("plant_list"), {"missing": "family"})
        self.assertContains(page, "· 1 accession · 0 families")
        self.assertNotContains(self.client.get(reverse("plant_list"), {"q": "nothing"}), "accession")

    def test_gaps_in_values_are_only_for_those_who_may_see_values(self):
        self.client.force_login(self.worker)
        page = self.client.get(reverse("plant_list"))
        self.assertNotContains(page, "No value")
        self.assertContains(page, "No location")
        self.assertEqual(self.found(missing="value"), [self.complete, self.sparse])

    def test_the_value_report_links_to_the_plants_with_no_value(self):
        self.client.force_login(self.manager)
        self.assertContains(self.client.get(reverse("value_report")), "?missing=value")


@override_settings(DATA_DIR=KEW_FOLDER, NUMBER_PREFIX="LR")
class EditPlantTests(TestCase):
    """One screen changes a plant's name, its acquisition and the plant itself."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        build_sample_checklist()

    @classmethod
    def setUpTestData(cls):
        from datetime import date
        cls.araceae = Family.objects.create(name="Araceae", group="monocot")
        cls.wrong = Taxon.objects.create(
            full_name="Monstera delicosa", botanical_name="Monstera delicosa", family=cls.araceae,
            common_name="cheese plant",
        )
        cls.bench = Location.objects.create(name="Bench 1")
        cls.shelf = Location.objects.create(name="Shelf 2")
        cls.nursery = Source.objects.create(name="A nursery")
        first = Accession.objects.create(
            year=2027, taxon=cls.wrong, date_acquired=date(2027, 3, 4), source=cls.nursery
        )
        cls.plant = Plant.objects.create(
            accession=first, location=cls.bench, value=Decimal("20.00"), label_exported_on=moment(2027, 4, 1)
        )
        cls.sibling = Plant.objects.create(accession=first, label_exported_on=moment(2027, 4, 1))
        cls.other = Plant.objects.create(
            accession=Accession.objects.create(year=2027, taxon=cls.wrong), label_exported_on=moment(2027, 4, 1)
        )
        everything = ("change_plant", "change_accession", "change_taxon", "add_location")
        cls.manager = user_with("manager", "view_values", *everything)
        cls.worker = user_with("worker", *everything)
        cls.viewer = user_with("viewer")

    def setUp(self):
        self.client.force_login(self.manager)
        self.url = reverse("edit_plant", args=[self.plant.pk])

    def values(self, **changes):
        """What the page would send back if only these boxes were changed."""
        form = self.client.get(self.url).context["form"]
        sent = {name: "" if form.initial.get(name) is None else form.initial[name] for name in form.fields}
        sent.update(changes)
        return sent

    def save(self, **changes):
        return self.client.post(self.url, self.values(**changes), follow=True)

    def test_the_boxes_of_the_plant_itself_come_first(self):
        # A scanned label opens this page, and where the plant is and how it is doing are
        # what is changed standing at it. What a name check found stays above all the boxes.
        text = self.client.get(self.url).content.decode()
        plant, name, acquisition = (text.index(f"<h2>{title}") for title in ("This plant", "The name", "The acquisition"))
        self.assertLess(plant, name)
        self.assertLess(name, acquisition)
        self.assertLess(text.index('id="id_status"'), text.index('id="id_full_name"'))
        checked = self.client.post(self.url, {**self.values(full_name="Monstera deliciosa"), "check_name": "1"})
        text = checked.content.decode()
        self.assertLess(text.index('id="renaming"'), text.index("<h2>This plant"))

    def test_a_save_that_fails_says_so_at_the_top_and_leads_to_the_box(self):
        # The page comes back at its top, and on a phone the box at fault is screens further
        # down: without a line up here a failed save looked like a tap that did not take.
        from datetime import date
        page = self.save(date_acquired="13/45/2027")
        text = page.content.decode()
        self.assertContains(page, "<strong>Not saved.</strong>")
        self.assertContains(
            page, '<a class="tap" href="#id_date_acquired">Date acquired</a>: Type the date as month/day/year'
        )
        self.assertLess(text.index("Not saved."), text.index("<h1>"))
        self.assertEqual(Accession.objects.get(pk=self.plant.accession_id).date_acquired, date(2027, 3, 4))
        # A page with nothing wrong says nothing of it, and neither does a name being checked.
        self.assertNotContains(self.client.get(self.url), "Not saved.")
        checked = self.client.post(self.url, {**self.values(full_name="Monstera deliciosa"), "check_name": "1"})
        self.assertNotContains(checked, "Not saved.")

    def test_a_phone_is_asked_not_to_correct_a_scientific_name(self):
        # Safari marked variegata as a mistake and offered variegate. The boxes for a
        # scientific name say they are not English; the others are left to the phone.
        text = self.client.get(self.url).content.decode()
        for box in ("full_name", "author", "family", "label_name", "parentage"):
            self.assertRegex(text, rf'<input[^>]*name="{box}"[^>]*autocorrect="off"[^>]*spellcheck="false"')
        for box in ("common_name", "source", "todo"):
            self.assertNotRegex(text, rf'<input[^>]*name="{box}"[^>]*autocorrect')
        # So do the boxes a name is searched for in.
        self.assertContains(self.client.get(reverse("plant_list")), 'aria-label="Search" autocorrect="off" spellcheck="false"')
        self.assertContains(self.client.get(reverse("check")), 'inputmode="search" autocorrect="off" spellcheck="false"')

    def test_a_date_nobody_has_a_record_of_can_be_marked_so(self):
        """A blank date is one still to be filled in; the tick says there is nothing to fill in."""
        from datetime import date

        def without_a_date():
            return set(self.client.get(reverse("plant_list"), {"missing": "date"}).context["page"].object_list)

        def accession():
            return Accession.objects.get(pk=self.other.accession_id)

        self.url = reverse("edit_plant", args=[self.other.pk])
        box = 'name="date_unknown" id="id_date_unknown" style="width:auto"'
        self.assertEqual(without_a_date(), {self.other})
        self.assertContains(as_reader(self.other), "date unknown")
        page = self.client.get(self.url)
        self.assertContains(page, "There is no record of the date")
        self.assertContains(page, box + ">")
        # Ticked: the date stays blank, and the plant is no longer among those missing one.
        self.save(date_unknown="on")
        self.assertEqual((accession().date_acquired, accession().date_unknown), (None, True))
        self.assertEqual(without_a_date(), set())
        self.assertContains(as_reader(self.other), "no record of the date")
        self.assertContains(self.client.get(self.url), box + " checked>")
        # Saving anything else leaves it ticked.
        self.save(parentage="unknown")
        self.assertTrue(accession().date_unknown)
        # A date that turns up is the record, and the tick goes.
        self.save(date_acquired="03/04/2027")
        self.assertEqual((accession().date_acquired, accession().date_unknown), (date(2027, 3, 4), False))
        self.assertNotContains(as_reader(self.other), "no record of the date")
        # Unticked with no date, the plant is back on the list.
        self.save(date_acquired="", date_unknown="on")
        self.save(date_unknown="")
        self.assertEqual((accession().date_acquired, accession().date_unknown), (None, False))
        self.assertEqual(without_a_date(), {self.other})

    def test_the_plants_own_address_leads_to_it_and_it_shows_the_plant_as_it_is(self):
        # For anyone who may edit, this is the plant's page: its own address, which a
        # scanned label and a plant's number on most pages open, leads here.
        self.assertRedirects(self.client.get(self.plant.get_absolute_url()), self.url)
        scanned = self.client.get(f"/p/{self.plant.pk}", follow=True)
        self.assertEqual(scanned.redirect_chain[-1][0], self.url)
        # Someone who may not edit is shown the plant to read, with no way to here.
        self.assertNotContains(as_reader(self.plant), self.url)
        page = self.client.get(self.url)
        form = page.context["form"]
        self.assertEqual(form.initial["full_name"], "Monstera delicosa")
        self.assertEqual(form.initial["source"], "A nursery")
        self.assertEqual(form.initial["location"], self.bench.pk)
        # It says what is shared with other plants.
        self.assertContains(page, "Shared by the 3 plants called Monstera delicosa")
        self.assertContains(page, f"Shared with {self.sibling.number}")

    def test_one_save_puts_each_change_where_it_belongs(self):
        from datetime import date
        page = self.save(
            common_name="Swiss cheese plant", native_range="Mexico", date_acquired="2027-05-06",
            source="Another nursery", received_as="cutting", location=self.shelf.pk, status="dead",
            value="35", value_basis="assessed", legacy_number=" 77 ", notes="Lower leaves yellow.",
        )
        self.assertRedirects(page, self.url)  # the page stays, saved
        self.assertContains(page, f"Saved {self.plant.number}.")
        plant = Plant.objects.get(pk=self.plant.pk)
        self.assertEqual(
            (plant.location, plant.status, plant.value, plant.value_basis, plant.legacy_number, plant.notes),
            (self.shelf, "dead", Decimal("35"), "assessed", "77", "Lower leaves yellow."),
        )
        accession = plant.accession
        self.assertEqual((accession.date_acquired, accession.received_as), (date(2027, 5, 6), "cutting"))
        self.assertEqual(accession.source.name, "Another nursery")
        self.assertEqual(Source.objects.count(), 2)
        taxon = accession.taxon
        self.assertEqual((taxon.pk, taxon.common_name, taxon.native_range), (self.wrong.pk, "Swiss cheese plant", "Mexico"))
        # The move and the death are in the plant's history, under the person's name.
        notes = {event.kind: (event.note, event.user) for event in plant.events.all()}
        self.assertEqual(notes["moved"], ("Moved from Bench 1 to Shelf 2.", self.manager))
        self.assertEqual(notes["died"], ("Status changed from alive to dead.", self.manager))

    def test_saving_with_nothing_changed_changes_nothing(self):
        before = Plant.objects.filter(pk=self.plant.pk).values().first()
        self.save()
        after = Plant.objects.filter(pk=self.plant.pk).values().first()
        before.pop("updated"), after.pop("updated")
        self.assertEqual(before, after)
        self.assertEqual(Event.objects.count(), 0)
        self.assertEqual(Taxon.objects.get(pk=self.wrong.pk).common_name, "cheese plant")

    def test_a_blank_box_clears_what_was_there(self):
        self.save(common_name="", source="", location="", family="", group="")
        plant = Plant.objects.get(pk=self.plant.pk)
        self.assertIsNone(plant.location)
        self.assertIsNone(plant.accession.source)
        self.assertEqual(plant.accession.taxon.common_name, "")
        self.assertIsNone(plant.accession.taxon.family)
        self.assertEqual(plant.events.get().note, "Location cleared; was Bench 1.")

    def test_a_new_place_can_be_typed(self):
        self.save(new_location="Greenhouse > Bench 9")
        plant = Plant.objects.get(pk=self.plant.pk)
        self.assertEqual(plant.location.path, "Greenhouse > Bench 9")

    def test_those_who_may_not_see_values_cannot_change_them(self):
        self.client.force_login(self.worker)
        page = self.client.get(self.url)
        self.assertNotIn("value", page.context["form"].fields)
        self.assertNotContains(page, "20.00")
        self.save(notes="Repotted.", value="1")
        plant = Plant.objects.get(pk=self.plant.pk)
        self.assertEqual((plant.notes, plant.value), ("Repotted.", Decimal("20.00")))

    def test_it_needs_permission(self):
        self.client.force_login(self.viewer)
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertEqual(self.client.post(self.url, {"status": "dead"}).status_code, 403)
        self.assertNotContains(self.client.get(self.plant.get_absolute_url()), self.url)
        # Someone who may change plants but not names or accessions gets the plant's own boxes only.
        self.client.force_login(user_with("mover", "change_plant"))
        form = self.client.get(self.url).context["form"]
        self.assertEqual(set(form.fields), {"location", "legacy_number", "status", "todo", "notes"})
        self.client.post(self.url, {"status": "alive", "location": self.shelf.pk, "full_name": "Welwitschia mirabilis"})
        plant = Plant.objects.get(pk=self.plant.pk)
        self.assertEqual((plant.location, plant.accession.taxon), (self.shelf, self.wrong))

    def test_a_mistake_in_a_box_is_shown_and_nothing_is_saved(self):
        page = self.client.post(self.url, self.values(value="lots", notes="x"))
        self.assertEqual(page.status_code, 200)
        self.assertIn("value", page.context["form"].errors)
        self.assertEqual(Plant.objects.get(pk=self.plant.pk).notes, "")

    # Coming from the plant list, and going back to it

    def test_a_number_on_a_list_of_gaps_opens_the_edit_page_and_saving_returns_to_the_list(self):
        listing = reverse("plant_list") + "?missing=value&q=monstera"
        page = self.client.get(listing)
        # On a list of plants that lack something (here a value), the number leads to Edit.
        way_back = "?next=%2Fcollection%2F%3Fmissing%3Dvalue%26q%3Dmonstera"
        edit = reverse("edit_plant", args=[self.sibling.pk])
        # It opens at the box for what is lacking, so the address ends with that box's name.
        self.assertContains(page, f'<a href="{edit}{way_back}#id_value" title="Edit {self.sibling.number}">{self.sibling.number}</a>', html=True)
        self.assertContains(self.client.get(self.url + way_back), 'id="id_value"')
        from .forms import EditPlantForm
        from .views import EDIT_AT, MISSING
        for gap, box in EDIT_AT.items():
            self.assertIn(gap, MISSING)
            self.assertIn(box, EditPlantForm.base_fields)
        self.assertNotContains(page, f'href="{self.sibling.get_absolute_url()}"')
        self.assertNotContains(page, ">Edit</a>")
        self.assertNotContains(page, "<input name=")  # no boxes in the rows any more
        page = self.client.get(self.url + way_back)
        self.assertContains(page, f'<input type="hidden" name="next" value="{listing.replace("&", "&amp;")}">', html=True)
        self.assertContains(page, "Save and go back to the list")
        saved = self.client.post(self.url, {**self.values(notes="From the list."), "next": listing}, follow=True)
        self.assertRedirects(saved, listing)
        self.assertContains(saved, f"Saved {self.plant.number}.")
        self.assertEqual(Plant.objects.get(pk=self.plant.pk).notes, "From the list.")
        # Looking a name up on the way keeps the way back.
        asked = self.client.post(self.url, {**self.values(full_name="Monstera deliciosa"), "next": listing})
        self.assertEqual(asked.context["next"], listing)
        # An address somewhere else is not followed.
        elsewhere = self.client.post(self.url, {**self.values(), "next": "https://example.com/"})
        self.assertRedirects(elsewhere, self.url)

    def test_on_any_other_list_too_a_number_opens_the_edit_page(self):
        edit, number = reverse("edit_plant", args=[self.sibling.pk]), self.sibling.number
        for query, way_back in (("", "%2Fcollection%2F"), ("?q=monstera", "%2Fcollection%2F%3Fq%3Dmonstera")):
            page = self.client.get(reverse("plant_list") + query)
            self.assertContains(page, f'<a href="{edit}?next={way_back}" title="Edit {number}">{number}</a>', html=True)
            self.assertNotContains(page, f'href="{self.sibling.get_absolute_url()}"')

    def test_a_number_opens_the_page_that_is_only_read_for_who_may_not_edit(self):
        edit, own = reverse("edit_plant", args=[self.sibling.pk]), self.sibling.get_absolute_url()
        number = self.sibling.number
        # Photos are added on Edit, at the top, so a plant without one opens there like any other.
        page = self.client.get(reverse("plant_list"), {"missing": "photo"})
        way_back = "?next=%2Fcollection%2F%3Fmissing%3Dphoto"
        self.assertContains(page, f'<a href="{edit}{way_back}" title="Edit {number}">{number}</a>', html=True)
        self.assertNotContains(page, f'href="{own}"')
        self.client.force_login(self.viewer)
        for params in ({}, {"missing": "location"}):
            page = self.client.get(reverse("plant_list"), params)
            self.assertContains(page, f'href="{own}"')
            self.assertNotContains(page, edit)

    def test_the_edit_page_holds_what_else_is_recorded_and_leads_to_the_public_page(self):
        from django.utils.formats import date_format
        self.plant.record_check("not_found", user=self.manager)
        Accession.objects.filter(pk=self.plant.accession_id).update(notes="Bought at auction.")
        Taxon.objects.filter(pk=self.wrong.pk).update(care_notes="Keep it out of the sun.", powo_id="87384-1")
        Plant.objects.filter(pk=self.plant.pk).update(extra={"Pot size": "2 gallon"})
        public = f'<a href="/p/{self.plant.pk}?view=public">Public page</a>'
        for address in (self.url, self.url + "?next=/collection/"):
            page = self.client.get(address)
            self.assertContains(page, public, html=True)
            # What was the plant's own page is all here now, so nothing leads to it.
            self.assertNotContains(page, "Check, photos and history")
            self.assertNotContains(page, f'href="{self.plant.get_absolute_url()}"')
            # No inventory check: that is made on the list of a location.
            self.assertNotContains(page, 'name="result"')
            # What the boxes do not hold.
            self.assertContains(page, "<h2>Also recorded</h2>", html=True)
            self.assertContains(page, "Plants of the World Online")
            self.assertContains(page, f"<dd>{date_format(timezone.localdate())}: not found</dd>", html=True)
            self.assertContains(page, "<dd>Bought at auction.</dd>", html=True)
            self.assertContains(page, "<dd>Keep it out of the sun.</dd>", html=True)
            self.assertContains(page, "<dd>2 gallon</dd>", html=True)
            self.assertContains(page, "Needs a new label")
            # The rest of its accession, and its history.
            self.assertContains(page, f"Other plants in accession {self.plant.accession.number}")
            self.assertContains(page, f'<a href="{self.sibling.get_absolute_url()}">{self.sibling.number}</a>', html=True)
            self.assertContains(page, "<td>Inventory check: not found</td>", html=True)
        # A label asked for again from here comes back here, with the way back to the list.
        there = self.url + "?next=/collection/"
        again = self.client.post(reverse("plant_relabel", args=[self.plant.pk]), {"next": there})
        self.assertRedirects(again, there)
        self.assertIsNone(Plant.objects.get(pk=self.plant.pk).label_exported_on)
        self.assertContains(self.client.get(self.url), '<span class="note">needs a new label</span>', html=True)

    def test_the_links_of_the_plants_page_are_under_the_heading(self):
        add = reverse("add_to_accession", args=[self.plant.pk])
        move = reverse("move_plant", args=[self.plant.pk])
        # Each is offered to those who may do it. Moving takes the right to delete accessions.
        page = self.client.get(self.url)
        self.assertNotContains(page, add)
        self.assertNotContains(page, move)
        self.client.force_login(user_with("boss", "change_plant", "add_plant", "delete_accession"))
        page = self.client.get(self.url)
        self.assertContains(page, f'<a href="{add}">Add plants to this accession</a>', html=True)
        self.assertContains(page, f'<a href="{move}">Move to another accession</a>', html=True)

    def test_the_edit_page_always_has_a_box_for_a_job(self):
        def job():
            return Plant.objects.values_list("todo", "todo_done").get(pk=self.plant.pk)

        self.assertContains(self.client.get(self.url), 'name="todo"')  # with no job yet
        self.save(todo="  repot,  and\tstake ")
        self.assertEqual(job(), ("repot, and stake", None))
        self.assertContains(self.client.get(self.url), 'value="repot, and stake"')
        # Saving anything else leaves a job that was ticked off as it is.
        ticked = timezone.now()
        Plant.objects.filter(pk=self.plant.pk).update(todo_done=ticked)
        self.assertContains(self.client.get(self.url), "Writing another job here replaces it.")
        self.save(notes="Repotted.")
        self.assertEqual(job(), ("repot, and stake", ticked))
        # Another job is one to do, and an empty box takes it away.
        self.save(todo="water it")
        self.assertEqual(job(), ("water it", None))
        self.save(todo="")
        self.assertEqual(job(), ("", None))
        # It is kept while a new name is being looked up.
        page = self.client.post(self.url, self.values(full_name="Monstera deliciosa", todo="repot"))
        self.assertEqual(page.context["form"].initial["todo"], "repot")

    def test_a_plant_page_leads_back_to_the_list_it_was_reached_from(self):
        plain = reverse("plant_list")
        # Reached by its own address, as from a scanned label, and not from a list.
        own = self.plant.get_absolute_url()
        self.assertContains(self.client.get(own, follow=True), f'<a href="{plain}">← Plants</a>', html=True)
        self.client.get(plain, {"missing": "value", "page": "1"})
        back = f'<a href="{plain}?missing=value&amp;page=1">← Back to the list</a>'
        page = self.client.get(own, follow=True)
        self.assertContains(page, back, html=True)
        # Cancel goes the same way, and Save stays.
        self.assertContains(page, f'<a href="{plain}?missing=value&amp;page=1" style="padding:10px 8px">Cancel</a>', html=True)
        self.assertNotContains(page, "Save and go back to the list")
        # After saving, the way back is still on the page.
        self.assertContains(self.save(notes="x"), back, html=True)
        # Looking at the whole list again forgets the filters.
        self.client.get(plain)
        self.assertContains(self.client.get(own, follow=True), f'<a href="{plain}">← Plants</a>', html=True)
        # Someone who may not edit has the same way back on the page they are shown.
        self.assertContains(as_reader(self.plant), f'<a href="{plain}">← Plants</a>', html=True)

    # Changing the name

    def test_a_new_name_is_looked_up_before_it_is_saved(self):
        page = self.client.post(self.url, self.values(full_name="Monstera deliciosa", notes="typed too"))
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "Saving changes the name")
        self.assertContains(page, "an accepted name")
        form = page.context["form"]
        # The new name's own details, not those of the name it replaces; the rest as typed.
        self.assertEqual(form.initial["author"], "Liebm.")
        self.assertEqual(form.initial["native_range"], "Mexico to Guatemala")
        self.assertEqual(form.initial["common_name"], "")
        self.assertEqual(form.initial["checked_name"], "Monstera deliciosa")
        self.assertEqual(form.initial["notes"], "typed too")
        # Other accessions have the old name, so the page asks how far the change goes.
        self.assertContains(page, 'name="rename_scope"', count=2)
        # Nothing has been changed yet.
        self.assertEqual(Plant.objects.get(pk=self.plant.pk).accession.taxon, self.wrong)
        self.assertEqual(Taxon.objects.count(), 1)

    def checked(self, name, url=None, **changes):
        """The boxes as they stand after Check name, ready to be saved."""
        url = url or self.url
        shown = self.client.get(url).context["form"]
        sent = {field: "" if shown.initial.get(field) is None else shown.initial[field] for field in shown.fields}
        form = self.client.post(url, {**sent, "full_name": name, "check_name": "1"}).context["form"]
        sent = {field: "" if form.initial.get(field) is None else form.initial[field] for field in form.fields}
        sent.update(changes)
        return sent

    def test_a_changed_name_moves_this_accession_only(self):
        page = self.client.post(self.url, self.checked("Monstera deliciosa"), follow=True)
        self.assertRedirects(page, self.url)
        self.assertContains(page, "The name is now Monstera deliciosa for 2 plants. New labels are needed.")
        right = Taxon.objects.get(full_name="Monstera deliciosa")
        self.assertEqual((right.author, right.powo_id, right.name_status, right.family), ("Liebm.", "87384-1", "matched", self.araceae))
        for plant in (self.plant, self.sibling):
            plant = Plant.objects.get(pk=plant.pk)
            self.assertEqual(plant.accession.taxon, right)
            self.assertIsNone(plant.label_exported_on)
        # The other accession keeps the old name, and its label.
        other = Plant.objects.get(pk=self.other.pk)
        self.assertEqual(other.accession.taxon, self.wrong)
        self.assertIsNotNone(other.label_exported_on)
        self.assertEqual(Taxon.objects.get(pk=self.wrong.pk).common_name, "cheese plant")

    def test_a_mistaken_name_can_be_put_right_for_every_plant_that_has_it(self):
        page = self.client.post(self.url, self.checked("Monstera deliciosa", rename_scope="all"), follow=True)
        self.assertContains(page, "The name is now Monstera deliciosa for 3 plants.")
        self.assertContains(page, "No plant is called Monstera delicosa any more, so that name was removed.")
        right = Taxon.objects.get()
        self.assertEqual(right.full_name, "Monstera deliciosa")
        self.assertEqual(Plant.objects.filter(accession__taxon=right, label_exported_on__isnull=True).count(), 3)

    def test_a_name_already_in_the_collection_is_used_not_copied(self):
        known = Taxon.objects.create(full_name="Welwitschia mirabilis", botanical_name="Welwitschia mirabilis", common_name="tree tumbo")
        sent = self.checked("welwitschia mirabilis")
        self.assertEqual(sent["common_name"], "tree tumbo")
        self.client.post(self.url, sent)
        self.assertEqual(Plant.objects.get(pk=self.plant.pk).accession.taxon, known)
        self.assertEqual(Taxon.objects.count(), 2)
        self.assertEqual(Taxon.objects.get(pk=known.pk).author, "Hook.f.")  # the gap filled from Kew

    def test_the_only_accession_of_a_name_takes_the_old_name_with_it(self):
        url = reverse("edit_plant", args=[self.other.pk])
        Accession.objects.filter(pk=self.plant.accession_id).update(
            taxon=Taxon.objects.create(full_name="Talisia princeps", botanical_name="Talisia princeps")
        )
        # No other accession has the old name now, so there is nothing to choose.
        asked = self.client.post(url, {"full_name": "Monstera deliciosa", "status": "alive"})
        self.assertContains(asked, "Saving changes the name")
        self.assertNotContains(asked, 'name="rename_scope"')
        page = self.client.post(url, self.checked("Monstera deliciosa", url=url), follow=True)
        self.assertContains(page, "No plant is called Monstera delicosa any more, so that name was removed.")
        self.assertFalse(Taxon.objects.filter(pk=self.wrong.pk).exists())
        self.assertEqual(Plant.objects.get(pk=self.other.pk).accession.taxon.full_name, "Monstera deliciosa")

    def test_check_name_on_the_name_as_it_is_fills_gaps_and_saves_nothing(self):
        page = self.client.post(self.url, self.values(full_name="Monstera delicosa", check_name="1", notes="kept"))
        self.assertEqual(page.status_code, 200)
        self.assertNotContains(page, "Saving changes the name")
        self.assertContains(page, "Did you mean")
        self.assertEqual(page.context["form"].initial["notes"], "kept")
        self.assertEqual(Plant.objects.get(pk=self.plant.pk).notes, "")

    def test_a_link_from_the_name_check_offers_that_name(self):
        page = self.client.get(self.url, {"name": "Monstera deliciosa"})
        self.assertContains(page, "Saving changes the name")
        self.assertEqual(page.context["form"].initial["full_name"], "Monstera deliciosa")
        self.assertEqual(page.context["form"].initial["location"], self.bench.pk)

    def test_only_the_capitals_of_a_name_can_be_corrected_in_place(self):
        Taxon.objects.filter(pk=self.wrong.pk).update(full_name="Monstera 'thai constellation'", botanical_name="Monstera", cultivar="'thai constellation'")
        self.save(full_name="Monstera 'Thai Constellation'")
        taxon = Taxon.objects.get()
        self.assertEqual((taxon.pk, taxon.full_name, taxon.cultivar), (self.wrong.pk, "Monstera 'Thai Constellation'", "'Thai Constellation'"))

    @override_settings(NUMBERS_MAY_CHANGE=True)
    def test_a_corrected_year_renumbers_while_numbers_may_change(self):
        page = self.save(date_acquired="2025-03-04", notes="After the renumbering.")
        plant = Plant.objects.get(pk=self.plant.pk)
        self.assertEqual(plant.number, "LR2025-1/A")
        self.assertEqual(plant.former_numbers, "LR2027-1/A")
        self.assertEqual(plant.notes, "After the renumbering.")
        self.assertEqual(Plant.objects.get(pk=self.sibling.pk).former_numbers, "LR2027-1/B")
        self.assertContains(page, "LR2027-1 is now LR2025-1, to match its date.")
        self.assertRedirects(page, self.url)


class PublicPageTests(TestCase):
    """What a visitor who is not logged in sees after scanning a label."""

    @classmethod
    def setUpTestData(cls):
        family = Family.objects.create(name="Sapindaceae", group="eudicot")
        cls.taxon = Taxon.objects.create(
            full_name="Talisia princeps", botanical_name="Talisia princeps", author="Oliv.", family=family,
            common_name="pitomba", native_range="Panama to Colombia",
        )
        accession = Accession.objects.create(
            year=2024, taxon=cls.taxon, source=Source.objects.create(name="A private nursery")
        )
        cls.plant = Plant.objects.create(
            accession=accession, location=Location.objects.create(name="Bench 9"),
            value=Decimal("1234.56"), notes="Scale on the stem.",
        )
        cls.plant.events.create(date=timezone.localdate(), kind="note", note="Sprayed for scale.")
        cls.other = Plant.objects.create(accession=Accession.objects.create(year=2024, taxon=cls.taxon))
        cls.worker = user_with("worker", "change_photo")
        cls.address = f"/p/{cls.plant.pk}"

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        settings = override_settings(MEDIA_ROOT=folder.name)
        settings.enable()
        self.addCleanup(settings.disable)

    def photo(self, taken, public=True, plant=None):
        from . import photos
        photo = photos.add(plant or self.plant, camera_photo(size=(800, 600), taken=f"{taken} 10:30:00"))
        photo.is_public = public
        photo.save()
        return photo

    def file(self, photo, size="full", plant=None):
        return reverse("public_photo", args=[(plant or self.plant).pk, photo.pk, size])

    def test_it_shows_the_name_and_where_the_plant_is_from(self):
        page = self.client.get(self.address)
        self.assertEqual(page.status_code, 200)
        for shown in ("<i>Talisia princeps</i>", "Oliv.", "pitomba", "Sapindaceae", "Panama to Colombia", self.plant.number):
            self.assertContains(page, shown)
        self.assertContains(page, '<meta name="robots" content="noindex">', html=True)
        # A code written in capitals, or scanned with a slash on the end, finds it too.
        for written in (self.address + "/", f"/p/{str(self.plant.pk).upper()}"):
            self.assertEqual(self.client.get(written).status_code, 200, written)

    def test_it_never_shows_what_is_for_staff(self):
        page = self.client.get(self.address)
        for private in ("1234", "1,234", "private nursery", "Scale on the stem", "Sprayed"):
            self.assertNotContains(page, private)
        # Nor does it lead to the login screen or the working pages.
        self.assertNotContains(page, 'href="/collection')
        self.assertNotContains(page, "Log in")
        # TEMPORARY: see visitor_photos.py. Without it this is the page above, with no settings.
        with self.settings(VISITOR_PHOTOS=False):
            self.assertNotContains(self.client.get(self.address), "<form")

    def test_a_plant_no_longer_in_the_collection_says_so(self):
        self.assertNotContains(self.client.get(self.address), "no longer in the collection")
        Plant.objects.filter(pk=self.plant.pk).update(status="dead")
        self.assertContains(self.client.get(self.address), "no longer in the collection")

    def test_it_says_where_the_plant_is_while_it_is_there_to_be_found(self):
        # Since 2026-12-21. Every place it is inside is named, outermost first.
        bench = Location.objects.get(name="Bench 9")
        bench.parent = Location.objects.create(name="Room 2")
        bench.save()
        self.assertContains(self.client.get(self.address), "<dt>Location</dt><dd>Room 2 &gt; Bench 9</dd>", html=True)
        # A plant with no place recorded has no such line, and nor has one that has died,
        # left, or not yet been found.
        self.assertNotContains(self.client.get(f"/p/{self.other.pk}"), "Location")
        for status in ("dead", "donated", "removed", "unknown"):
            Plant.objects.filter(pk=self.plant.pk).update(status=status)
            page = self.client.get(self.address)
            self.assertNotContains(page, "Bench 9", msg_prefix=status)
            self.assertNotContains(page, "Location", msg_prefix=status)

    def test_public_photos_are_shown_newest_first_and_the_others_are_not(self):
        old = self.photo("2020:05:01")
        new = self.photo("2023:07:09")
        hidden = self.photo("2024:01:01", public=False)
        elsewhere = self.photo("2024:02:02", plant=self.other)
        page = self.client.get(self.address)
        self.assertEqual(page.context["photos"], [new, old])
        # The newest is the large picture; both are among the small ones beneath it.
        self.assertContains(page, f'id="shown" src="{self.file(new)}"')
        self.assertContains(page, self.file(new, "small"))
        self.assertContains(page, self.file(old, "small"))
        self.assertNotContains(page, str(hidden.pk))
        self.assertNotContains(page, str(elsewhere.pk))

        # The files are served without a login, and only those.
        served = self.client.get(self.file(new))
        self.assertEqual((served.status_code, served["Content-Type"]), (200, "image/jpeg"))
        self.assertIn("public", served["Cache-Control"])
        b"".join(served.streaming_content)
        small = self.client.get(self.file(old, "small"))
        self.assertEqual(small.status_code, 200)
        b"".join(small.streaming_content)
        self.assertEqual(self.client.get(self.file(hidden)).status_code, 404)
        self.assertEqual(self.client.get(self.file(elsewhere)).status_code, 404)  # another plant's
        self.assertEqual(self.client.get(self.file(new, "huge")).status_code, 404)
        # The working pages' own address for a photo still asks for a login.
        self.assertEqual(self.client.get(reverse("photo_file", args=[new.pk, "full"])).status_code, 302)

    def test_one_photo_has_no_row_of_small_ones_and_none_has_no_picture(self):
        self.assertNotContains(self.client.get(self.address), 'id="shown"')
        self.photo("2023:07:09")
        page = self.client.get(self.address)
        self.assertContains(page, 'id="shown"')
        self.assertNotContains(page, 'id="thumbs"')

    def test_at_most_a_dozen_photos_are_shown(self):
        for day in range(1, 15):
            self.photo(f"2023:07:{day:02d}")
        self.assertEqual(len(self.client.get(self.address).context["photos"]), 12)

    def test_a_hidden_plant_or_name_shows_nothing_and_neither_does_a_strange_code(self):
        photo = self.photo("2023:07:09")
        Plant.objects.filter(pk=self.plant.pk).update(is_public=False)
        hidden = self.client.get(self.address)
        self.assertContains(hidden, "Nothing to show for this label", status_code=404)
        self.assertNotContains(hidden, "Talisia princeps", status_code=404)
        self.assertEqual(self.client.get(self.file(photo)).status_code, 404)
        # The other plant of the name is still on view, until the name itself is hidden.
        self.assertEqual(self.client.get(f"/p/{self.other.pk}").status_code, 200)
        Taxon.objects.filter(pk=self.taxon.pk).update(is_public=False)
        self.assertContains(self.client.get(f"/p/{self.other.pk}"), "Nothing to show", status_code=404)
        # A code that belongs to no plant gets the very same page, and no login screen.
        for written in ("/p/c8944207-fccd-487d-911c-629d467f025e", "/p/not-a-code"):
            self.assertEqual(self.client.get(written).content, hidden.content, written)
            self.assertEqual(self.client.get(written).status_code, 404)

    def test_a_plant_in_a_hidden_place_shows_nothing(self):
        # Since 2026-12-21 a place can be hidden, and with it every plant in it or in a
        # place inside it. Such a plant is as a hidden plant is.
        photo = self.photo("2023:07:09")
        room = Location.objects.create(name="Room 2", is_public=False)
        Location.objects.filter(name="Bench 9").update(parent=room)
        hidden = self.client.get(self.address)
        self.assertContains(hidden, "Nothing to show for this label", status_code=404)
        for absent in ("Talisia princeps", "Bench 9", "Room 2"):
            self.assertNotContains(hidden, absent, status_code=404)
        self.assertEqual(hidden.content, self.client.get("/p/not-a-code").content)
        self.assertEqual(self.client.get(self.file(photo)).status_code, 404)
        # A plant of the same name that is somewhere else, or nowhere, is still on view.
        self.assertEqual(self.client.get(f"/p/{self.other.pk}").status_code, 200)
        # Someone logged in still gets the working page, and sees what a visitor sees.
        self.client.force_login(self.worker)
        self.assertRedirects(self.client.get(self.address), self.plant.get_absolute_url())
        self.assertEqual(self.client.get(self.address, {"view": "public"}).status_code, 404)
        self.client.logout()
        # The place put back on view, its plants are too.
        Location.objects.filter(name="Room 2").update(is_public=True)
        shown = self.client.get(self.address)
        self.assertContains(shown, "<dt>Location</dt><dd>Room 2 &gt; Bench 9</dd>", html=True)
        self.assertEqual(self.client.get(self.file(photo)).status_code, 200)

    def test_someone_logged_in_goes_to_the_working_page_and_can_look_at_the_public_one(self):
        self.client.force_login(self.worker)
        self.assertRedirects(self.client.get(self.address), self.plant.get_absolute_url())
        working = self.client.get(self.plant.get_absolute_url())
        self.assertContains(working, f'<a href="{self.address}?view=public">Public page</a>', html=True)
        page = self.client.get(self.address, {"view": "public"})
        self.assertTemplateUsed(page, "collection/public_plant.html")
        self.assertNotContains(page, "1234")
        # A hidden plant looks to them as it does to a visitor.
        Plant.objects.filter(pk=self.plant.pk).update(is_public=False)
        self.assertEqual(self.client.get(self.address, {"view": "public"}).status_code, 404)

    def test_a_photo_is_public_unless_it_is_ticked_as_private_on_its_own_page(self):
        from . import photos
        photo = photos.add(self.plant, camera_photo(size=(800, 600)))
        self.assertTrue(photo.is_public)  # with nothing said
        self.assertEqual(self.client.get(self.address).context["photos"], [photo])
        self.client.force_login(self.worker)
        page = self.client.get(photo.get_absolute_url())
        self.assertContains(page, "on the public page")
        self.assertContains(page, '<input type="checkbox" name="private" style="width:auto">', html=True)
        # Ticked: off the public page, and its file is no longer handed out there.
        self.client.post(photo.get_absolute_url(), {"caption": "", "date": "2023-07-09", "private": "on"})
        self.assertFalse(Photo.objects.get(pk=photo.pk).is_public)
        self.assertContains(self.client.get(photo.get_absolute_url()), 'name="private" style="width:auto" checked')
        self.client.logout()
        self.assertEqual(self.client.get(self.address).context["photos"], [])
        self.assertEqual(self.client.get(self.file(photo)).status_code, 404)
        # Unticked again, or a caption saved with the box left alone: public.
        self.client.force_login(self.worker)
        self.client.post(photo.get_absolute_url(), {"caption": "In flower", "date": "2023-07-09"})
        self.assertTrue(Photo.objects.get(pk=photo.pk).is_public)

    def test_photos_from_before_the_public_page_are_made_public(self):
        from importlib import import_module
        from django.apps import apps
        photo = self.photo("2023:07:09", public=False)
        import_module("collection.migrations.0010_photos_public_by_default").make_public(apps, None)
        self.assertTrue(Photo.objects.get(pk=photo.pk).is_public)


class PublicIndexTests(TestCase):
    """The plants as someone who is not logged in sees them at /collection/ (2026-12-21)."""

    @classmethod
    def setUpTestData(cls):
        soapberries = Family.objects.create(name="Sapindaceae", group="eudicot")
        arums = Family.objects.create(name="Araceae", group="monocot")
        stonecrops = Family.objects.create(name="Crassulaceae", group="eudicot")
        ungrouped = Family.objects.create(name="Oddaceae")
        room = Location.objects.create(name="Room 2")
        cls.bench = Location.objects.create(name="Bench 9", parent=room)
        patio = Location.objects.create(name="Patio")
        nursery = Source.objects.create(name="A private nursery")

        def name(full_name, family=None, **more):
            return Taxon.objects.create(full_name=full_name, botanical_name=more.pop("botanical", full_name), family=family, **more)

        def plant(taxon, place=None, **more):
            accession = Accession.objects.create(year=2024, taxon=taxon, source=nursery, id_qualifier=more.pop("qualifier", ""))
            return Plant.objects.create(accession=accession, location=place, **more)

        cls.talisia = name("Talisia princeps", soapberries, common_name="pitomba")
        # One name acquired twice, and one of those acquisitions divided in two.
        cls.first = plant(cls.talisia, cls.bench, value=Decimal("1234.56"), notes="Scale on the stem.")
        cls.second = plant(cls.talisia, patio)
        cls.division = Plant.objects.create(accession=cls.first.accession, location=patio)
        cls.titan = plant(name("Amorphophallus titanum", arums, common_name="titan arum"), room, qualifier="cf.")
        plant(name("× Graptoveria 'Debbie'", stonecrops, botanical="× Graptoveria", cultivar="'Debbie'"), room)
        plant(name("aloe from the sale", ungrouped, botanical=""), room)
        plant(name("NO ID", botanical=""), room)
        # None of these is to be seen: hidden by name, hidden by plant, dead, given away, not yet found.
        plant(name("Hiddenia secreta", soapberries, is_public=False), room)
        plant(name("Concealia privata", soapberries), room, is_public=False)
        for status in ("dead", "donated", "removed", "unknown"):
            plant(name(f"Absentia {status}", arums), room, status=status)
        cls.worker = user_with("worker")

    def names(self, page):
        """The names on the page, section by section, in the order they are shown."""
        return [
            (section["title"], [
                entry["taxon"].full_name
                for part in [*section.get("families", []), section] for entry in part.get("entries", [])
            ])
            for section in page.context["sections"]
        ]

    def test_a_visitor_is_shown_the_index_and_not_the_login_screen(self):
        page = self.client.get("/collection/")
        self.assertEqual(page.status_code, 200)
        self.assertTemplateUsed(page, "collection/public_index.html")
        self.assertContains(page, "<h1>The collection</h1>")
        self.assertContains(page, "7 living plants · 5 names · 4 families")
        # Kept out of search engines, like a plant's page.
        self.assertContains(page, '<meta name="robots" content="noindex">', html=True)
        # The way in for the people who work here, who have this address by heart. Nothing
        # else on the page leads to the working pages.
        self.assertContains(page, '<a href="/collection/login/" rel="nofollow">Log in</a>')
        self.assertNotContains(page, 'href="/collection/plants/')
        self.assertNotContains(page, "Add plant")

    def test_by_family_the_names_are_under_their_group_and_family(self):
        page = self.client.get("/collection/")
        # The groups in their usual order; a family with no group after them, and the names
        # with no family last. Within a family the names are in order.
        self.assertEqual(self.names(page), [
            ("Monocots", ["Amorphophallus titanum"]),
            ("Eudicots", ["× Graptoveria 'Debbie'", "Talisia princeps"]),
            ("Other families", ["aloe from the sale"]),
            ("Family not recorded", ["NO ID"]),
        ])
        families = [family["name"] for section in page.context["sections"] for family in section.get("families", [])]
        self.assertEqual(families, ["Araceae", "Crassulaceae", "Sapindaceae", "Oddaceae"])
        # A family is a line that opens, with how many names it has; so is a name.
        self.assertContains(page, '<span class="what">Sapindaceae</span><span class="count">1</span>', html=True)
        self.assertContains(page, "<details", count=4 + 5)
        # It is the page a visitor starts on, and the one marked as shown.
        self.assertContains(page, '<a href="/collection/" aria-current="page">By family</a>', html=True)
        self.assertContains(page, '<a href="/collection/?by=name">A to Z</a>', html=True)

    def test_from_a_to_z_the_names_are_under_their_first_letter(self):
        page = self.client.get("/collection/", {"by": "name"})
        # A hybrid sign in front is passed over, and capitals make no difference.
        self.assertEqual(self.names(page), [
            ("A", ["aloe from the sale", "Amorphophallus titanum"]),
            ("G", ["× Graptoveria 'Debbie'"]),
            ("N", ["NO ID"]),
            ("T", ["Talisia princeps"]),
        ])
        self.assertContains(page, '<a href="/collection/?by=name" aria-current="page">A to Z</a>', html=True)
        self.assertNotContains(page, 'class="family"')
        # Each letter is a heading, and the letters at the top lead to them.
        for number, letter in enumerate("AGNT", start=1):
            self.assertContains(page, f'<a href="#s{number}">{letter}</a>', html=True)
            self.assertContains(page, f'<h2 id="s{number}">{letter}</h2>', html=True)
        # A name with no letter in it is put last, under a sign of its own.
        Taxon.objects.filter(full_name="NO ID").update(full_name="2024?")
        self.assertEqual(self.names(self.client.get("/collection/", {"by": "name"}))[-1], ("#", ["2024?"]))

    def test_a_name_is_there_once_and_opens_to_its_plants_and_where_they_are(self):
        for address in ("/collection/", "/collection/?by=name"):
            page = self.client.get(address)
            # One line for the name, however many times it was acquired, with how many plants.
            self.assertContains(page, "<i>Talisia princeps</i>", count=1, msg_prefix=address)
            self.assertContains(
                page, '<span class="what"><i>Talisia princeps</i><span class="common">pitomba</span></span><span class="count">3</span>',
                html=True, msg_prefix=address,
            )
            # Each plant in number order: its number, every place it is inside, and the way
            # to its own page. The whole line is the link.
            numbers = [plant.number for plant in (self.first, self.division, self.second)]
            self.assertEqual(numbers, ["2024-1/A", "2024-1/B", "2024-2/A"])
            at = [page.content.decode().index(f">{number}<") for number in numbers]
            self.assertEqual(at, sorted(at), address)
            self.assertContains(
                page,
                f'<li><a href="/p/{self.first.pk}"><span><span class="number">2024-1/A</span></span>'
                '<span class="place">Room 2 &gt; Bench 9</span></a></li>',
                html=True, msg_prefix=address,
            )
            # A name with one plant has no count; a doubt about the name is beside the number.
            self.assertContains(
                page, '<span class="what"><i>Amorphophallus titanum</i><span class="common">titan arum</span></span>',
                html=True, msg_prefix=address,
            )
            self.assertContains(page, '<span class="muted">(cf.)</span>', html=True, msg_prefix=address)

    def test_only_living_plants_on_public_view_are_listed(self):
        for address in ("/collection/", "/collection/?by=name"):
            page = self.client.get(address)
            for absent in ("Hiddenia", "Concealia", "Absentia"):
                self.assertNotContains(page, absent, msg_prefix=address)
        # A plant that is found, or put back on view, joins the list.
        Plant.objects.filter(accession__taxon__full_name="Absentia unknown").update(status="alive")
        Taxon.objects.filter(full_name="Hiddenia secreta").update(is_public=True)
        page = self.client.get("/collection/")
        self.assertContains(page, "9 living plants · 7 names · 4 families")
        # With nothing to show, the page says so.
        Plant.objects.update(status="unknown")
        page = self.client.get("/collection/")
        self.assertContains(page, "There are no plants to show yet.")
        self.assertContains(page, "0 living plants · 0 names · 0 families")

    def test_a_hidden_place_takes_its_plants_off_the_index(self):
        # Room 2 holds four of the plants itself and a fifth on Bench 9, which is inside it.
        Location.objects.filter(name="Room 2").update(is_public=False)
        for address in ("/collection/", "/collection/?by=name"):
            page = self.client.get(address)
            self.assertContains(page, "2 living plants · 1 name · 1 family", msg_prefix=address)
            for absent in ("Room 2", "Bench 9", "Amorphophallus", "Graptoveria", "aloe from the sale", "NO ID", str(self.first.pk)):
                self.assertNotContains(page, absent, msg_prefix=address)
            # The name is still there for its plants elsewhere.
            self.assertContains(page, '<span class="count">2</span>', html=True, msg_prefix=address)
            self.assertContains(page, f'href="/p/{self.second.pk}"', msg_prefix=address)
        # Hiding the bench alone hides only what is on it.
        Location.objects.filter(name="Room 2").update(is_public=True)
        Location.objects.filter(name="Bench 9").update(is_public=False)
        page = self.client.get("/collection/")
        self.assertContains(page, "6 living plants · 5 names · 4 families")
        self.assertNotContains(page, "Bench 9")
        self.assertContains(page, '<span class="place">Room 2</span>', html=True)
        # A place can be six deep. Hidden at the top, it is hidden all the way down, and
        # the page is still made from one question to the database.
        place = None
        for name in ("Grounds", "Garden", "Bed 4", "North end", "Trellis", "Top wire"):
            place = Location.objects.create(name=name, parent=place)
        Plant.objects.filter(pk=self.second.pk).update(location=place)
        with self.assertNumQueries(1):
            page = self.client.get("/collection/")
        self.assertContains(page, "Grounds &gt; Garden &gt; Bed 4 &gt; North end &gt; Trellis &gt; Top wire")
        Location.objects.filter(name="Grounds").update(is_public=False)
        with self.assertNumQueries(1):
            page = self.client.get("/collection/")
        self.assertContains(page, "5 living plants · 5 names · 4 families")
        self.assertNotContains(page, "Top wire")

    def test_a_place_is_hidden_and_shown_in_edit_records(self):
        self.client.force_login(user_with("editor", "view_location", "change_location"))
        address = reverse("admin:collection_location_change", args=[self.bench.pk])
        page = self.client.get(address)
        self.assertRegex(page.content.decode(), r'<input type="checkbox" name="is_public"[^>]* checked>')
        self.assertContains(page, "Untick to hide this place, and every plant in it or in a place inside it, from public pages.")
        # Unticked and saved: a box that is not ticked is simply not sent.
        self.client.post(address, {"name": "Bench 9", "parent": self.bench.parent_id, "kind": ""})
        self.assertFalse(Location.objects.get(pk=self.bench.pk).is_public)
        self.assertFalse(Location.objects.get(pk=self.bench.pk).on_public_view)
        self.assertTrue(Location.objects.get(name="Room 2").on_public_view)
        # The list of places says which are hidden, and can be narrowed to them.
        listing = self.client.get(reverse("admin:collection_location_changelist"), {"is_public__exact": "0"})
        self.assertContains(listing, "Room 2 &gt; Bench 9")
        self.assertNotContains(listing, "Patio")
        self.client.logout()
        self.assertNotContains(self.client.get("/collection/"), "Bench 9")
        # A place made by typing its name where one is needed is on view, unless it is inside a hidden one.
        self.assertTrue(Location.named("Shade house").is_public)
        self.assertFalse(Location.named("Room 2 > Bench 9 > Tray 1").on_public_view)

    def test_it_never_shows_what_is_for_staff(self):
        for address in ("/collection/", "/collection/?by=name"):
            page = self.client.get(address)
            for private in ("1234", "1,234", "private nursery", "Scale on the stem"):
                self.assertNotContains(page, private, msg_prefix=address)

    def test_the_whole_page_is_made_from_one_question_to_the_database(self):
        # However many plants and places there are. A place inside two others is the deepest read at once.
        for address in ("/collection/", "/collection/?by=name"):
            with self.assertNumQueries(1):
                self.client.get(address)

    def test_someone_logged_in_gets_the_plant_list_and_can_look_at_the_index(self):
        self.client.force_login(self.worker)
        self.assertTemplateUsed(self.client.get("/collection/"), "collection/plant_list.html")
        page = self.client.get("/collection/", {"view": "public"})
        self.assertTemplateUsed(page, "collection/public_index.html")
        # They stay on the public pages: the other arrangement and each plant's page are the
        # public ones too. There is nothing to log in to.
        self.assertContains(page, '<a href="/collection/?by=name&amp;view=public">A to Z</a>', html=True)
        self.assertContains(page, f'href="/p/{self.first.pk}?view=public"')
        self.assertNotContains(page, "Log in")
        self.assertContains(self.client.get("/collection/", {"by": "name", "view": "public"}), '<a href="/collection/?view=public">By family</a>', html=True)
        # The name at the top leads back to work.
        self.assertContains(page, '<a class="brand" href="/collection/">')


class VisitorPhotoTests(TestCase):
    """TEMPORARY, with visitor_photos.py: a photo added from a plant's public page, with no login."""

    @classmethod
    def setUpTestData(cls):
        taxon = Taxon.objects.create(full_name="Talisia princeps", botanical_name="Talisia princeps")
        accession = Accession.objects.create(year=2024, taxon=taxon)
        cls.plant = Plant.objects.create(accession=accession)
        cls.other = Plant.objects.create(accession=accession)
        cls.worker = user_with("worker", "add_photo", "change_photo")
        cls.page = f"/p/{cls.plant.pk}"

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        settings = override_settings(MEDIA_ROOT=self.folder, VISITOR_PHOTOS=True)
        settings.enable()
        self.addCleanup(settings.disable)

    def send(self, *files, plant=None, **more):
        return self.client.post(
            reverse("visitor_photo", args=[(plant or self.plant).pk]), {"photos": list(files), **more}
        )

    def test_the_public_page_offers_it(self):
        page = self.client.get(self.page)
        self.assertContains(page, "Add a photo of this plant")
        self.assertContains(page, f'action="{self.page}/photos/add"')
        self.assertContains(page, "csrfmiddlewaretoken")
        self.assertContains(page, "looked at before they are shown")
        # It still does not lead to the login or the working pages.
        self.assertNotContains(page, 'href="/collection')
        self.assertNotContains(page, 'action="/collection')

    def test_a_visitors_photo_is_kept_like_any_other_but_waits_to_be_shown(self):
        from PIL import Image
        response = self.send(camera_photo(turned=True))
        self.assertRedirects(response, f"{self.page}?photo=thanks#add-photo", fetch_redirect_response=False)
        photo = Photo.objects.get()
        self.assertEqual(photo.plant, self.plant)
        self.assertEqual(str(photo.date), "2021-06-15")
        self.assertEqual((photo.width, photo.height), (1500, 2000))  # reduced and turned upright
        with Image.open(photo.image.path) as saved:
            self.assertEqual(dict(saved.getexif()), {})               # where it was taken is not kept
        self.assertTrue(photo.small)
        # Recorded under a login that nobody can use.
        self.assertEqual(photo.added_by.username, "visitor")
        self.assertFalse(photo.added_by.is_active)
        self.assertFalse(photo.added_by.has_usable_password())
        self.assertFalse(self.client.login(username="visitor", password=""))
        # The visitor is thanked and told it waits; the photo is not on the public page,
        # and its file is not handed out.
        page = self.client.get(response["Location"])
        self.assertContains(page, "Thank you")
        self.assertContains(page, "once someone at the collection has looked at it")
        self.assertFalse(photo.is_public)
        self.assertEqual(page.context["photos"], [])
        self.assertNotContains(page, str(photo.pk))
        self.assertEqual(
            self.client.get(reverse("public_photo", args=[self.plant.pk, photo.pk, "full"])).status_code, 404
        )

    def test_someone_logged_in_sees_it_and_makes_it_public(self):
        self.send(camera_photo())
        photo = Photo.objects.get()
        self.client.force_login(self.worker)
        self.assertContains(self.client.get(self.plant.get_absolute_url()), photo.get_absolute_url())
        own = self.client.get(photo.get_absolute_url())
        self.assertContains(own, "added by visitor")
        self.assertContains(own, "private")
        # The plant list says one is waiting and leads to the list of them.
        plants = self.client.get(reverse("plant_list"))
        self.assertContains(plants, "1 photo from visitors</a> is waiting to be looked at.")
        waiting = self.client.get(plants.context["visitor_photos"]["link"])
        self.assertContains(waiting, reverse("photo_file", args=[photo.pk, "small"]))
        # Unticking Private on the photo's page puts it on the public page.
        self.client.post(photo.get_absolute_url(), {"caption": "", "date": "2021-06-15"})
        self.assertNotContains(self.client.get(reverse("plant_list")), "from visitors")
        self.client.logout()
        self.assertEqual(self.client.get(self.page).context["photos"], [photo])

    def test_the_plant_list_says_nothing_when_none_are_waiting(self):
        self.client.force_login(self.worker)
        self.assertNotContains(self.client.get(reverse("plant_list")), "from visitors")
        self.assertFalse(User.objects.filter(username="visitor").exists())

    def test_the_date_can_come_from_the_browser(self):
        self.send(camera_photo(taken=None), taken="2019-03-02")
        self.assertEqual(str(Photo.objects.get().date), "2019-03-02")

    def test_only_pictures_of_a_usual_kind_and_size_are_taken(self):
        from PIL import Image
        from . import visitor_photos
        notes = SimpleUploadedFile("notes.jpg", b"<script>not a picture</script>", content_type="image/jpeg")
        other_kind = io.BytesIO()
        Image.new("RGB", (40, 30)).save(other_kind, "TIFF")
        tiff = SimpleUploadedFile("scan.jpg", other_kind.getvalue(), content_type="image/jpeg")
        for sent in ([notes], [tiff], []):
            response = self.send(*sent)
            said = "none" if not sent else "unusable"
            self.assertRedirects(response, f"{self.page}?photo={said}#add-photo", fetch_redirect_response=False)
        self.assertContains(self.client.get(f"{self.page}?photo=unusable"), "could not be used as a photo")
        self.assertContains(self.client.get(f"{self.page}?photo=none"), "No photo was chosen.")
        with mock.patch.object(visitor_photos, "MAX_BYTES", 1000):
            self.send(camera_photo())
        with mock.patch.object(visitor_photos, "MAX_PIXELS", 1_000_000):
            self.send(camera_photo())
        self.assertEqual(Photo.objects.count(), 0)
        self.assertEqual(list(self.folder.rglob("*.*")), [])
        # A good one among bad ones is kept, and PNG and WebP are fine.
        webp = io.BytesIO()
        Image.new("RGB", (40, 30)).save(webp, "WEBP")
        self.send(notes, photo_file(), SimpleUploadedFile("a.webp", webp.getvalue(), content_type="image/webp"))
        self.assertEqual(Photo.objects.count(), 2)

    def test_only_so_many_are_taken_in_a_day(self):
        from . import visitor_photos
        small = lambda: camera_photo(size=(400, 300))
        with mock.patch.object(visitor_photos, "MOST_AT_ONCE", 2):
            self.send(small(), small(), small())
        self.assertEqual(Photo.objects.count(), 2)  # the first two of one sending
        with mock.patch.object(visitor_photos, "PER_PLANT_A_DAY", 3):
            self.send(small(), small())
            self.assertEqual(self.plant.photos.count(), 3)
            response = self.send(small())
            self.assertRedirects(response, f"{self.page}?photo=full#add-photo", fetch_redirect_response=False)
            self.assertContains(self.client.get(response["Location"]), "try again tomorrow")
            self.send(small(), plant=self.other)  # another plant still has room
            self.assertEqual(self.other.photos.count(), 1)
        with mock.patch.object(visitor_photos, "IN_ALL_A_DAY", 4):
            self.send(small(), plant=self.other)   # but not past the day's total
            self.assertEqual(Photo.objects.count(), 4)
            # Yesterday's do not count, nor do photos added by people who are logged in.
            Photo.objects.filter(plant=self.other).update(created=timezone.now() - timedelta(days=2))
            self.client.force_login(self.worker)
            self.client.post(reverse("add_photos", args=[self.other.pk]), {"photos": [small()]})
            self.client.logout()
            self.send(small(), plant=self.other)
            self.assertEqual(Photo.objects.count(), 6)

    def test_not_for_a_hidden_plant_or_an_unknown_code_or_by_looking(self):
        import uuid
        Plant.objects.filter(pk=self.other.pk).update(is_public=False)
        self.assertEqual(self.send(camera_photo(), plant=self.other).status_code, 404)
        # Nor for a plant in a place that is hidden.
        Plant.objects.filter(pk=self.plant.pk).update(location=Location.objects.create(name="At home", is_public=False))
        self.assertEqual(self.send(camera_photo()).status_code, 404)
        Plant.objects.filter(pk=self.plant.pk).update(location=None)
        self.assertEqual(self.client.post(f"/p/{uuid.uuid4()}/photos/add", {"photos": [camera_photo()]}).status_code, 404)
        self.assertEqual(self.client.get(f"{self.page}/photos/add").status_code, 405)
        self.assertEqual(Photo.objects.count(), 0)

    def test_a_page_from_elsewhere_cannot_send_one(self):
        from django.test import Client
        strict = Client(enforce_csrf_checks=True)
        refused = strict.post(reverse("visitor_photo", args=[self.plant.pk]), {"photos": [camera_photo()]})
        self.assertEqual(refused.status_code, 403)
        self.assertEqual(Photo.objects.count(), 0)

    def test_switched_off(self):
        with self.settings(VISITOR_PHOTOS=False):
            page = self.client.get(self.page)
            self.assertEqual(page.status_code, 200)
            self.assertNotContains(page, "Add a photo")
            self.assertNotContains(page, "<form")
            self.assertEqual(self.send(camera_photo()).status_code, 404)
        self.assertEqual(Photo.objects.count(), 0)

    def test_a_plant_that_is_gone_is_not_asked_for_photos(self):
        Plant.objects.filter(pk=self.plant.pk).update(status="dead")
        page = self.client.get(self.page)
        self.assertContains(page, "no longer in the collection")
        self.assertNotContains(page, "Add a photo of this plant")
        # Nor is one taken from a page that was open before it died.
        self.assertEqual(self.send(camera_photo()).status_code, 404)
        self.assertFalse(Photo.objects.exists())
        # The other plant of the accession is still there, and still asks.
        self.assertContains(self.client.get(f"/p/{self.other.pk}"), "Add a photo of this plant")

    def test_someone_logged_in_trying_it_is_sent_back_to_the_public_page(self):
        self.client.force_login(self.worker)
        response = self.send(camera_photo())
        self.assertRedirects(
            response, f"{self.page}?photo=thanks&view=public#add-photo", fetch_redirect_response=False
        )
        self.assertContains(self.client.get(response["Location"]), "Thank you")
        self.assertEqual(Photo.objects.get().added_by.username, "visitor")


@override_settings(NUMBER_PREFIX="LR", LABEL_NAME_LENGTH=27)  # a fixed length, whatever the setting is
class NameForLabelsTests(TestCase):
    """A name too long for a label is not shortened by rule: a person gives a shorter one."""

    LONG = "Myrtillocactus geometrizans 'Fukurokuryuzinboku'"

    @classmethod
    def setUpTestData(cls):
        cls.long = Taxon.objects.create(
            full_name=cls.LONG, botanical_name="Myrtillocactus geometrizans", cultivar="'Fukurokuryuzinboku'",
        )
        cls.short = Taxon.objects.create(full_name="Monstera deliciosa", botanical_name="Monstera deliciosa")
        # Each has its date acquired, so that only a name can hold a label back here.
        dated = {"year": 2025, "date_acquired": date(2025, 5, 1)}
        accession = Accession.objects.create(taxon=cls.long, **dated)
        cls.plant = Plant.objects.create(accession=accession)
        cls.twin = Plant.objects.create(accession=accession)
        cls.doubtful = Plant.objects.create(accession=Accession.objects.create(taxon=cls.long, id_qualifier="cf.", **dated))
        cls.plain = Plant.objects.create(accession=Accession.objects.create(taxon=cls.short, **dated))
        everything = ("add_plant", "change_plant", "change_accession", "change_taxon")
        cls.worker = user_with("worker", *everything)

    def setUp(self):
        self.client.force_login(self.worker)
        self.url = reverse("edit_plant", args=[self.plant.pk])

    def values(self, **changes):
        form = self.client.get(self.url).context["form"]
        sent = {name: "" if form.initial.get(name) is None else form.initial[name] for name in form.fields}
        sent.update(changes)
        return sent

    def label_rows(self):
        import csv
        from .views import label_file
        text = label_file(Plant.objects.all()).decode("utf-8-sig")
        return {row["plant_number"]: row for row in csv.DictReader(io.StringIO(text))}

    def test_the_edit_page_asks_for_one_when_the_name_is_too_long(self):
        page = self.client.get(self.url)
        self.assertContains(page, "Name for labels")
        # It says which name is too long: the box it stands beside is empty.
        self.assertContains(page, "The scientific name above is 48 characters, and about 27 fit on a label.")
        self.assertTrue(page.context["form"].fields["label_name"].wanted)
        # A name that fits has the box too, without being asked to fill it.
        page = self.client.get(reverse("edit_plant", args=[self.plain.pk]))
        self.assertNotContains(page, "The scientific name above is")
        self.assertContains(page, "Only for a name longer than 27 characters")

    def test_what_is_given_is_saved_for_every_plant_of_the_name(self):
        Plant.objects.filter(pk__in=[self.plant.pk, self.doubtful.pk]).update(label_exported_on=timezone.now())
        page = self.client.post(self.url, self.values(label_name="  M. geometrizans  'Fukuroku' "), follow=True)
        self.assertEqual(Taxon.objects.get(pk=self.long.pk).label_name, "M. geometrizans 'Fukuroku'")
        # Labels already made show the long name, so those plants need new ones.
        self.assertContains(page, "The name on labels changed, so 2 plants need a new label.")
        self.assertFalse(Plant.objects.filter(label_exported_on__isnull=False).exists())
        # Now that it has one, the page no longer asks, and the plant's page shows it.
        self.assertNotContains(self.client.get(self.url), "The scientific name above is")
        self.assertContains(as_reader(self.plant), "<dd>M. geometrizans &#x27;Fukuroku&#x27;</dd>", html=True)
        # Saving again with nothing changed asks for no new labels.
        Plant.objects.filter(pk=self.plant.pk).update(label_exported_on=timezone.now())
        self.assertNotContains(self.client.post(self.url, self.values(), follow=True), "name on labels changed")
        self.assertTrue(Plant.objects.filter(pk=self.plant.pk, label_exported_on__isnull=False).exists())

    def test_one_that_would_not_fit_either_is_refused(self):
        page = self.client.post(self.url, self.values(label_name="Myrtillocactus geometrizans Fuk"))
        self.assertEqual(page.status_code, 200)
        self.assertIn("That is 31 characters. About 27 fit on a label.", page.context["form"].errors["label_name"])
        # It is now the name in the box that is too long, and the page says so.
        self.assertContains(page, "This name for labels is too long: about 27 characters fit on a label.")
        self.assertNotContains(page, "The scientific name above is")
        self.assertEqual(Taxon.objects.get(pk=self.long.pk).label_name, "")
        with override_settings(LABEL_NAME_LENGTH=31):
            self.client.post(self.url, self.values(label_name="Myrtillocactus geometrizans Fuk"))
        self.assertEqual(Taxon.objects.get(pk=self.long.pk).label_name, "Myrtillocactus geometrizans Fuk")

    def test_the_label_file_has_it_in_a_column_of_its_own(self):
        rows = self.label_rows()
        # Until a shorter name is given, the whole name is what there is to print.
        self.assertEqual(rows[self.plant.number]["label_name"], self.LONG)
        Taxon.objects.filter(pk=self.long.pk).update(label_name="Myrtillocactus geometrizans")
        rows = self.label_rows()
        row = rows[self.plant.number]
        self.assertEqual(row["label_name"], "Myrtillocactus geometrizans")
        # The other columns still have the name in full.
        self.assertEqual((row["scientific_name"], row["botanical_name"], row["cultivar"]),
                         (self.LONG, "Myrtillocactus geometrizans", "'Fukurokuryuzinboku'"))
        # A doubt about the name is printed with either.
        self.assertEqual(rows[self.doubtful.number]["label_name"], "Myrtillocactus geometrizans (cf.)")
        self.assertEqual(rows[self.doubtful.number]["scientific_name"], self.LONG + " (cf.)")
        # A name that fits is its own label name.
        self.assertEqual(rows[self.plain.number]["label_name"], "Monstera deliciosa")

    def test_the_plant_list_finds_the_names_still_too_long(self):
        listing = reverse("plant_list") + "?missing=label_name"
        page = self.client.get(listing)
        self.assertContains(page, '<option value="label_name" selected>Name too long for a label</option>', html=True)
        self.assertEqual(list(page.context["page"].object_list), [self.plant, self.twin, self.doubtful])
        # The number leads to the Edit page, as for the other gaps.
        self.assertContains(page, f'href="{self.url}?next=')
        self.client.post(self.url, {**self.values(label_name="M. geometrizans"), "next": listing})
        self.assertEqual(list(self.client.get(listing).context["page"].object_list), [])
        # How long is too long follows the setting.
        Taxon.objects.filter(pk=self.long.pk).update(label_name="")
        with override_settings(LABEL_NAME_LENGTH=60):
            self.assertEqual(list(self.client.get(listing).context["page"].object_list), [])
        with override_settings(LABEL_NAME_LENGTH=12):
            self.assertEqual(len(self.client.get(listing).context["page"].object_list), 4)

    def test_the_labels_page_warns_before_a_file_is_made(self):
        page = self.client.get(reverse("labels"))
        self.assertContains(page, "3 of them have a name longer than 27 characters")
        self.assertContains(page, f'href="{reverse("plant_list")}?missing=label_name"')
        Taxon.objects.filter(pk=self.long.pk).update(label_name="M. geometrizans")
        self.assertNotContains(self.client.get(reverse("labels")), "longer than 27 characters")

    def test_the_page_that_is_only_read_says_when_one_is_needed(self):
        # Someone who may edit is asked for it at the box: see the test above.
        self.assertContains(as_reader(self.plant), "too long to fit (48 characters)")
        self.assertNotContains(as_reader(self.plain), "Name on labels")

    @override_settings(DATA_DIR=KEW_FOLDER)
    def test_add_plant_asks_too_and_saves_what_is_given(self):
        build_sample_checklist()
        name = "Monstera deliciosa 'Thai Constellation'"
        page = self.client.get(reverse("add_plant"), {"name": name})
        self.assertContains(page, "The scientific name above is 39 characters, and about 27 fit on a label.")
        data = {k: ("" if v is None else v) for k, v in page.context["form"].initial.items()}
        self.client.post(reverse("add_plant"), {**data, "label_name": "Monstera 'Thai Constellation'"})
        self.assertFalse(Taxon.objects.filter(full_name=name).exists())  # 29 characters: refused
        self.client.post(reverse("add_plant"), {**data, "label_name": "M. 'Thai Constellation'"})
        self.assertEqual(Taxon.objects.get(full_name=name).label_name, "M. 'Thai Constellation'")
        # The next plant of that name starts with the label name already filled in.
        again = self.client.get(reverse("add_plant"), {"name": name})
        self.assertEqual(again.context["form"].initial["label_name"], "M. 'Thai Constellation'")
        self.assertNotContains(again, "The scientific name above is")

    def test_a_different_name_does_not_inherit_the_label_name(self):
        Taxon.objects.filter(pk=self.long.pk).update(label_name="M. geometrizans")
        asked = self.client.post(self.url, self.values(full_name="Monstera deliciosa", label_name="M. geometrizans"))
        self.assertEqual(asked.context["form"].initial["label_name"], "")

    # The last check, when a label file is made

    def test_making_a_label_file_leaves_out_the_names_too_long(self):
        page = self.client.post(reverse("labels"), {"action": "export"}, follow=True)
        self.assertEqual(list(Plant.objects.filter(label_exported_on__isnull=False)), [self.plain])
        self.assertContains(page, "A new label file was made, with 1 plant.")
        self.assertContains(page, "3 plants were left out, because their names are too long for a label.")
        # They are still waiting, and the page says why.
        self.assertContains(page, "3 of 4 plants need a label")
        self.assertContains(page, "They are left out of the file, and stay on this list")
        # With shorter names they go through; nothing is said about names any more.
        Taxon.objects.filter(pk=self.long.pk).update(label_name="M. geometrizans")
        page = self.client.post(reverse("labels"), {"action": "export"}, follow=True)
        self.assertEqual(Plant.objects.filter(label_exported_on__isnull=False).count(), 4)
        self.assertNotContains(page, "left out")
        self.assertNotContains(page, 'name="long"')

    def test_only_long_names_there_makes_no_file_and_says_so(self):
        Plant.objects.filter(pk=self.plain.pk).update(label_exported_on=timezone.now())
        page = self.client.post(reverse("labels"), {"action": "export"}, follow=True)
        self.assertEqual(Plant.objects.filter(label_exported_on__isnull=False).count(), 1)
        self.assertContains(page, "3 plants were left out")
        self.assertNotContains(page, "No plants there need a label.")

    def test_they_can_be_let_through_on_purpose(self):
        self.assertContains(self.client.get(reverse("labels")), "Include the 3 whose names are too long for a label")
        self.client.post(reverse("labels"), {"action": "export", "long": "on"})
        self.assertEqual(Plant.objects.filter(label_exported_on__isnull=False).count(), 4)

    # A doubt about the name is printed after it, so it counts

    def test_a_doubt_after_the_name_counts_towards_the_room(self):
        Taxon.objects.filter(pk=self.long.pk).update(label_name="Myrtillocactus geometrizans")  # 27, a fit
        listing = reverse("plant_list") + "?missing=label_name"
        # ...except on the plant whose label says "(cf.)" as well.
        self.assertEqual(list(self.client.get(listing).context["page"].object_list), [self.doubtful])
        self.assertTrue(Plant.objects.get(pk=self.doubtful.pk).label_name_too_long)
        self.assertFalse(Plant.objects.get(pk=self.plant.pk).label_name_too_long)
        self.assertContains(as_reader(self.doubtful), "too long to fit (33 characters)")
        edit = reverse("edit_plant", args=[self.doubtful.pk])
        page = self.client.get(edit)
        self.assertContains(page, "With (cf.) after it, this name for labels is too long: about 27 characters fit on a label.")
        self.assertContains(page, 'data-limit="21"')
        # The same name for labels is refused from this plant's page, and a shorter one taken.
        form = page.context["form"]
        sent = {name: "" if form.initial.get(name) is None else form.initial[name] for name in form.fields}
        refused = self.client.post(edit, sent)
        self.assertIn("With (cf.) after it that is 33 characters. About 27 fit on a label.", refused.context["form"].errors["label_name"])
        self.client.post(edit, {**sent, "label_name": "M. geometrizans"})
        self.assertEqual(list(self.client.get(listing).context["page"].object_list), [])
        # With no name for labels at all, it is the scientific name that is too long.
        Taxon.objects.filter(pk=self.long.pk).update(label_name="")
        self.assertContains(self.client.get(edit), "With (cf.) after it, the scientific name above is 54 characters,")
        # Making a label file holds back exactly the plants that the list finds.
        Taxon.objects.filter(pk=self.long.pk).update(label_name="Myrtillocactus geometrizans")
        self.client.post(reverse("labels"), {"action": "export"})
        self.assertEqual(list(Plant.objects.filter(label_exported_on__isnull=True)), [self.doubtful])


@override_settings(NUMBER_PREFIX="LR")
class DescriptionTests(TestCase):
    """A short paragraph about an accession, written by staff, for the public page."""

    @classmethod
    def setUpTestData(cls):
        taxon = Taxon.objects.create(full_name="Welwitschia mirabilis", botanical_name="Welwitschia mirabilis")
        accession = Accession.objects.create(year=2025, taxon=taxon, notes="Staff only: watch for mealybug.")
        cls.plant = Plant.objects.create(accession=accession)
        cls.twin = Plant.objects.create(accession=accession)
        cls.other = Plant.objects.create(accession=Accession.objects.create(year=2025, taxon=taxon))
        cls.worker = user_with("worker", "add_plant", "change_plant", "change_accession", "change_taxon")

    def test_it_is_written_on_the_edit_page_and_shown_for_every_plant_of_the_accession(self):
        self.client.force_login(self.worker)
        url = reverse("edit_plant", args=[self.plant.pk])
        form = self.client.get(url).context["form"]
        self.assertIn("description", [field.name for field in form.acquisition_fields()])
        sent = {name: "" if form.initial.get(name) is None else form.initial[name] for name in form.fields}
        words = "Two leaves, and only two, for a thousand years.\n\nGrown from seed."
        self.client.post(url, {**sent, "description": f"  {words}  "})
        self.assertEqual(Accession.objects.get(pk=self.plant.accession_id).description, words)
        self.assertContains(as_reader(self.plant), "<p>Two leaves, and only two, for a thousand years.</p>", html=True)
        self.client.logout()
        for plant in (self.plant, self.twin):
            page = self.client.get(f"/p/{plant.pk}")
            self.assertContains(page, "<p>Two leaves, and only two, for a thousand years.</p>", html=True)
            self.assertContains(page, "<p>Grown from seed.</p>", html=True)
            self.assertNotContains(page, "mealybug")  # the accession's notes stay private
        # A plant of another accession of the same name has no description of its own.
        self.assertNotContains(self.client.get(f"/p/{self.other.pk}"), "Two leaves")

    def test_add_plant_takes_one_too(self):
        self.client.force_login(self.worker)
        page = self.client.get(reverse("add_plant"), {"name": "Welwitschia mirabilis"})
        data = {k: ("" if v is None else v) for k, v in page.context["form"].initial.items()}
        self.client.post(reverse("add_plant"), {**data, "description": "A gift from the desert.", "legacy_number": "2"})
        self.assertEqual(Accession.objects.order_by("-created").first().description, "A gift from the desert.")

    def test_the_list_shows_the_date_acquired_and_not_the_old_number_or_status(self):
        from datetime import date
        self.client.force_login(self.worker)
        Plant.objects.filter(pk=self.plant.pk).update(legacy_number="OLD-77")
        Accession.objects.filter(pk=self.plant.accession_id).update(date_acquired=date(2024, 9, 13))
        dated = Plant.objects.create(accession=Accession.objects.create(
            year=2019, taxon=self.plant.accession.taxon, date_acquired=date(2019, 3, 2),
        ))
        page = self.client.get(reverse("plant_list"))
        self.assertContains(page, ">Acquired</a>")
        self.assertContains(page, "13 Sep 2024")
        for gone in ("Old no.", "OLD-77", ">Status<", '<span class="tag ">Alive</span>'):
            self.assertNotContains(page, gone)
        # The old number still finds the plant.
        self.assertEqual(list(self.client.get(reverse("plant_list"), {"q": "OLD-77"}).context["page"].object_list), [self.plant])
        # The list can be put in order of date: plants with no date first, then oldest first.
        ordered = list(self.client.get(reverse("plant_list"), {"sort": "acquired"}).context["page"].object_list)
        self.assertEqual(ordered, [self.other, dated, self.plant, self.twin])
        # A plant that is not alive says so beside its name, when such plants are listed.
        Plant.objects.filter(pk=self.other.pk).update(status="dead")
        self.assertNotContains(self.client.get(reverse("plant_list")), "tag gone")
        self.assertContains(self.client.get(reverse("plant_list"), {"status": "all"}), '<span class="tag gone">Dead</span>', html=True)

    def test_plant_numbers_are_set_on_the_left(self):
        self.client.force_login(self.worker)
        page = self.client.get(reverse("plant_list"))
        self.assertContains(page, f'<td class="plantno"><a href="{reverse("edit_plant", args=[self.plant.pk])}?next=')
        self.assertNotContains(page, '<td class="num"><a')


def finding(status="", authority="", source_url="", note=""):
    return conservation.Finding(status=status, authority=authority, source_url=source_url, note=note)


@override_settings(NUMBER_PREFIX="LR")
class ConservationTests(TestCase):
    """A name's conservation status: looked up by Claude, shown to the public, corrected by staff."""

    @classmethod
    def setUpTestData(cls):
        family = Family.objects.create(name="Araucariaceae", group="conifer")
        cls.rare = Taxon.objects.create(full_name="Wollemia nobilis", botanical_name="Wollemia nobilis", family=family)
        cls.cultivar = Taxon.objects.create(
            full_name="Wollemia nobilis 'Dwarf'", botanical_name="Wollemia nobilis", cultivar="'Dwarf'", family=family,
        )
        cls.hybrid = Taxon.objects.create(full_name="Iris × germanica 'Sambuca'", botanical_name="Iris × germanica", cultivar="'Sambuca'", is_hybrid=True)
        cls.genus = Taxon.objects.create(full_name="Hoya 'Mathilde'", botanical_name="Hoya", cultivar="'Mathilde'")
        cls.plant = Plant.objects.create(accession=Accession.objects.create(year=2025, taxon=cls.rare))
        Plant.objects.create(accession=Accession.objects.create(year=2025, taxon=cls.cultivar))
        Plant.objects.create(accession=Accession.objects.create(year=2025, taxon=cls.hybrid))
        Plant.objects.create(accession=Accession.objects.create(year=2025, taxon=cls.genus), status="dead")
        everything = ("add_plant", "change_plant", "change_accession", "change_taxon")
        cls.manager = user_with("manager", *everything)
        cls.viewer = user_with("viewer")
        cls.found = finding(
            "Critically  Endangered", "IUCN Red List", "https://www.iucnredlist.org/species/34926/2857143",
            "Assessed 2011. Also Endangered under Australia's EPBC Act.",
        )

    def listed(self, status, authority="IUCN Red List"):
        Taxon.objects.filter(pk=self.rare.pk).update(
            conservation_status=status, conservation_authority=authority, conservation_checked=timezone.localdate(),
        )
        return self.client.get(f"/p/{self.plant.pk}")

    # How a status is shown

    def test_red_for_endangered_yellow_for_other_special_statuses_and_nothing_for_the_rest(self):
        for status in ("Endangered", "Critically Endangered", "critically endangered (CR)", "Extinct in the Wild"):
            self.assertEqual(conservation_level(status), "danger", status)
        # California Rare Plant Ranks 1A, 1B.1 and 1B.2 count as endangered, however the rank is written.
        for status in ("1A", "CNPS 1A", "1a", "1B.1", "1B.2", "CNPS 1B.2", "1b.1", "Rank 1B.2 (CNPS)"):
            self.assertEqual(conservation_level(status), "danger", status)
        for status in ("Threatened", "Vulnerable", "Near Threatened", "Rare", "Species of concern",
                       "1B.3", "1B", "2A", "2B.2", "4.3", "11A", "1AB", "11B.2", "1B.25"):
            self.assertEqual(conservation_level(status), "watch", status)
        for status in ("", "  ", "Least Concern", "Not Evaluated", "Data Deficient", "Not listed", "Not threatened", "Secure", "Delisted"):
            self.assertEqual(conservation_level(status), "", status)

    def test_the_public_page_says_so_and_names_the_authority(self):
        page = self.client.get(f"/p/{self.plant.pk}")
        self.assertNotContains(page, 'class="status')  # nothing known, nothing said
        page = self.listed("Endangered", "US Endangered Species Act")
        self.assertContains(page, '<p class="status danger"><strong>Endangered</strong> · US Endangered Species Act</p>', html=True)
        page = self.listed("Vulnerable")
        self.assertContains(page, '<p class="status watch"><strong>Vulnerable</strong> · IUCN Red List</p>', html=True)
        # A plant of no special concern is not marked, though the record says it was assessed.
        page = self.listed("Least Concern")
        self.assertNotContains(page, 'class="status')
        self.assertNotContains(page, "Least Concern")
        # What staff are told about the lookup is not for visitors.
        Taxon.objects.filter(pk=self.rare.pk).update(conservation_status="Endangered", conservation_note="Staff note.", conservation_source="https://example.org/x")
        page = self.client.get(f"/p/{self.plant.pk}")
        self.assertNotContains(page, "Staff note.")
        self.assertNotContains(page, "example.org")

    # Looking it up

    def test_what_claude_finds_is_saved_as_found(self):
        with mock.patch.object(conservation, "look_up", return_value=self.found) as asked:
            line = conservation.record(self.rare)
        asked.assert_called_once_with("Wollemia nobilis", "Araucariaceae")
        taxon = Taxon.objects.get(pk=self.rare.pk)
        self.assertEqual(
            (taxon.conservation_status, taxon.conservation_authority, taxon.conservation_source, taxon.conservation_checked),
            ("Critically Endangered", "IUCN Red List", "https://www.iucnredlist.org/species/34926/2857143", timezone.localdate()),
        )
        self.assertIn("EPBC", taxon.conservation_note)
        self.assertEqual(line, "Wollemia nobilis: Critically Endangered (IUCN Red List).")
        self.assertContains(self.client.get(f"/p/{self.plant.pk}"), "Critically Endangered")

    def test_a_cultivar_takes_the_listing_of_its_species_without_asking_again(self):
        with mock.patch.object(conservation, "look_up", return_value=self.found) as asked:
            conservation.record(self.rare)
            conservation.record(self.cultivar)
        self.assertEqual(asked.call_count, 1)
        self.assertEqual(Taxon.objects.get(pk=self.cultivar.pk).conservation_status, "Critically Endangered")

    def test_hybrids_and_names_without_a_species_are_not_asked_about(self):
        self.assertTrue(conservation.has_species(self.rare))
        self.assertFalse(conservation.has_species(self.hybrid))
        self.assertFalse(conservation.has_species(self.genus))
        self.assertFalse(conservation.has_species(Taxon(full_name="Medinilla sp. 'Gregori Hambali'", botanical_name="Medinilla")))
        with mock.patch.object(conservation, "look_up") as asked:
            conservation.record(self.hybrid)
        asked.assert_not_called()
        hybrid = Taxon.objects.get(pk=self.hybrid.pk)
        self.assertEqual((hybrid.conservation_status, hybrid.conservation_checked), ("", timezone.localdate()))

    def test_nothing_found_is_recorded_as_looked_up_with_nothing(self):
        nothing = finding("", "IUCN Red List", "https://example.org/", "Not assessed by the IUCN; not listed under the ESA.")
        with mock.patch.object(conservation, "look_up", return_value=nothing):
            self.assertEqual(conservation.record(self.rare), "Wollemia nobilis: no listing found.")
        taxon = Taxon.objects.get(pk=self.rare.pk)
        self.assertEqual((taxon.conservation_status, taxon.conservation_authority, taxon.conservation_source), ("", "", ""))
        self.assertEqual(taxon.conservation_checked, timezone.localdate())
        self.assertIn("Not assessed", taxon.conservation_note)

    def test_a_source_that_is_not_a_web_address_is_not_kept(self):
        odd = finding("Vulnerable", "IUCN Red List", "javascript:alert(1)", "")
        with mock.patch.object(conservation, "look_up", return_value=odd):
            conservation.record(self.rare)
        self.assertEqual(Taxon.objects.get(pk=self.rare.pk).conservation_source, "")

    def test_the_lookup_is_asked_for_short_plain_english(self):
        asked = conservation.INSTRUCTIONS
        for said in (
            "a college student who is not studying biology", "every word of them is English",
            "never the code alone", 'Not "NOM-059-SEMARNAT-2010"', "Write the note in English too.",
        ):
            self.assertIn(said, asked)
        fields = conservation.Finding.model_fields
        self.assertIn("Always in English", fields["status"].description)
        self.assertIn("Always in English", fields["authority"].description)
        # What it is told to write fits the line, and is coloured as its words say.
        for authority in (
            "IUCN Red List", "US Endangered Species Act", "NatureServe", "California Rare Plant Rank",
            "California Endangered Species Act", "South Africa Red List", "Mexico endangered species law",
            "Queensland endangered species law",
        ):
            self.assertIn(f'"{authority}"', asked)
            self.assertLessEqual(len(authority), conservation.BRIEF)
        for status, level in (
            ("Rare (1B.2)", "danger"), ("Watch List (4.2)", "watch"), ("Imperiled (G2)", "watch"),
            ("Special Protection", "watch"), ("Near Threatened", "watch"), ("Secure (G5)", ""),
        ):
            self.assertIn(status.split(" (")[0], asked)
            self.assertLessEqual(len(status), 30)
            self.assertEqual(conservation_level(status), level, status)

    def test_a_long_explanation_in_brackets_is_left_off_and_a_short_one_is_kept(self):
        wordy = finding(
            "1B.2 (Rare, Threatened or Endangered in California and Elsewhere; Moderately threatened in California)",
            "California Rare Plant Rank  (CNPS Inventory of Rare Plants)", "https://rareplants.cnps.org/", "",
        )
        with mock.patch.object(conservation, "look_up", return_value=wordy):
            line = conservation.record(self.rare)
        taxon = Taxon.objects.get(pk=self.rare.pk)
        self.assertEqual((taxon.conservation_status, taxon.conservation_authority), ("1B.2", "California Rare Plant Rank"))
        self.assertEqual(line, "Wollemia nobilis: 1B.2 (California Rare Plant Rank).")
        # The rank is shown in red for what it is, not because its explanation said "Endangered".
        self.assertEqual(taxon.conservation_level, "danger")

        Taxon.objects.filter(pk=self.rare.pk).update(conservation_checked=None)
        short = finding("Apparently Secure (G4)", "Red List of South African Plants (SANBI)", "https://example.org/", "")
        with mock.patch.object(conservation, "look_up", return_value=short):
            conservation.record(self.rare)
        taxon = Taxon.objects.get(pk=self.rare.pk)
        self.assertEqual(
            (taxon.conservation_status, taxon.conservation_authority),
            ("Apparently Secure (G4)", "Red List of South African Plants (SANBI)"),
        )

    def test_a_failed_lookup_leaves_the_name_to_be_tried_again(self):
        with mock.patch.object(conservation, "look_up", side_effect=conservation.LookupFailed("The service is busy.")):
            conservation.work([self.rare.pk])
        self.assertIsNone(Taxon.objects.get(pk=self.rare.pk).conservation_checked)

    def test_what_someone_set_while_the_lookup_ran_is_not_overwritten(self):
        def meanwhile(*args):
            Taxon.objects.filter(pk=self.rare.pk).update(
                conservation_status="Rare", common_name="Wollemi pine", conservation_checked=timezone.localdate(),
            )
            return self.found
        with mock.patch.object(conservation, "look_up", side_effect=meanwhile):
            line = conservation.record(self.rare)
        taxon = Taxon.objects.get(pk=self.rare.pk)
        self.assertEqual((taxon.conservation_status, taxon.common_name), ("Rare", "Wollemi pine"))
        self.assertIn("left as it is", line)

    def test_a_new_name_is_looked_up_in_the_background_once_it_is_saved(self):
        self.client.force_login(self.manager)
        page = self.client.get(reverse("add_plant"), {"name": "Agathis robusta"})
        data = {k: ("" if v is None else v) for k, v in page.context["form"].initial.items()}
        with mock.patch.object(conservation, "start") as start:
            with self.captureOnCommitCallbacks(execute=True):
                self.client.post(reverse("add_plant"), data)
            start.assert_called_once_with([Taxon.objects.get(full_name="Agathis robusta").pk])
            # Another plant of a name already in the collection asks nothing.
            start.reset_mock()
            with self.captureOnCommitCallbacks(execute=True):
                self.client.post(reverse("add_plant"), data)
            start.assert_not_called()

    def test_nothing_is_started_while_tests_run_or_without_a_key(self):
        with mock.patch.object(conservation.threading, "Thread") as thread:
            self.assertFalse(conservation.start([self.rare.pk]))  # the tests' own setting
            with override_settings(CONSERVATION_LOOKUPS=True), mock.patch.dict("os.environ", {"ANTHROPIC_API_KEY": ""}):
                self.assertFalse(conservation.start([self.rare.pk]))
            with override_settings(CONSERVATION_LOOKUPS=True), mock.patch.dict("os.environ", {"ANTHROPIC_API_KEY": "x"}):
                self.assertFalse(conservation.start([]))
                thread.assert_not_called()
                self.assertTrue(conservation.start([self.rare.pk]))
            thread.assert_called_once()

    def test_work_looks_up_only_names_not_looked_up_yet(self):
        other = Taxon.objects.create(full_name="Agathis robusta", botanical_name="Agathis robusta")
        Taxon.objects.filter(pk=other.pk).update(conservation_checked=timezone.localdate(), conservation_status="Rare")
        with mock.patch.object(conservation, "look_up", return_value=self.found) as asked:
            conservation.work([self.rare.pk, other.pk])
        asked.assert_called_once_with("Wollemia nobilis", "Araucariaceae")
        self.assertEqual(Taxon.objects.get(pk=other.pk).conservation_status, "Rare")

    # Many names at once

    def test_a_batch_waits_between_searches_and_only_between_searches(self):
        other = Taxon.objects.create(full_name="Agathis robusta", botanical_name="Agathis robusta")
        names = [self.hybrid.pk, self.rare.pk, self.cultivar.pk, other.pk]  # no search, search, same species, search
        with mock.patch.object(conservation, "look_up", return_value=self.found) as asked, \
                mock.patch.object(conservation.time, "sleep") as wait:
            conservation.work(names, pause=30)
        self.assertEqual(asked.call_count, 2)
        wait.assert_called_once_with(30)  # once, before the second search; nothing after the last
        self.assertFalse(Taxon.objects.filter(pk__in=names, conservation_checked__isnull=True).exists())

    def test_only_one_batch_runs_at_a_time(self):
        self.assertFalse(conservation.running())
        turn = conservation.take_turn()
        try:
            self.assertTrue(conservation.running())
            with self.assertRaises(conservation.Busy):
                conservation.take_turn()
            with override_settings(CONSERVATION_LOOKUPS=True), mock.patch.dict("os.environ", {"ANTHROPIC_API_KEY": "x"}):
                with self.assertRaises(conservation.Busy):
                    conservation.start_batch([self.rare.pk])
                # The page says so, offers no button, and a second press starts nothing.
                self.client.force_login(self.manager)
                page = self.client.get(reverse("conservation"))
                self.assertContains(page, "Names are being looked up now")
                self.assertNotContains(page, "Look them up")
                page = self.client.post(reverse("conservation"), {"count": "10"}, follow=True)
                self.assertContains(page, "Names are already being looked up.")
                # So does the command.
                from django.core.management.base import CommandError
                with self.assertRaises(CommandError):
                    call_command("look_up_conservation", pause=0, stdout=io.StringIO())
        finally:
            conservation.give_up_turn(turn)
        self.assertFalse(conservation.running())

    def test_a_batch_gives_up_its_turn_when_it_is_done(self):
        with override_settings(CONSERVATION_LOOKUPS=True), mock.patch.dict("os.environ", {"ANTHROPIC_API_KEY": "x"}):
            with mock.patch.object(conservation.threading, "Thread") as thread:
                self.assertTrue(conservation.start_batch([self.hybrid.pk]))
            self.assertTrue(conservation.running())  # claimed for the batch
            target, arguments = thread.call_args.kwargs["target"], thread.call_args.kwargs["args"]
            with mock.patch.object(conservation.connections, "close_all"):
                target(*arguments)  # what the thread would do
        self.assertFalse(conservation.running())
        self.assertIsNotNone(Taxon.objects.get(pk=self.hybrid.pk).conservation_checked)

    def test_a_hundred_names_can_be_asked_for_and_no_more(self):
        family = Family.objects.get(name="Araucariaceae")
        for number in range(120):
            taxon = Taxon.objects.create(full_name=f"Araucaria number{number}", botanical_name=f"Araucaria number{number}", family=family)
            Plant.objects.create(accession=Accession.objects.create(year=2020, taxon=taxon))
        self.client.force_login(self.manager)
        with override_settings(CONSERVATION_LOOKUPS=True), mock.patch.dict("os.environ", {"ANTHROPIC_API_KEY": "x"}):
            self.assertContains(self.client.get(reverse("conservation")), "<option>100</option>", html=True)
            with mock.patch.object(conservation, "start_batch", return_value=True) as start:
                page = self.client.post(reverse("conservation"), {"count": "500"}, follow=True)
        self.assertEqual(len(start.call_args.args[0]), 100)
        self.assertContains(page, "about 125 minutes in all")

    # Putting it right by hand

    def test_staff_can_correct_it_on_the_edit_page_and_it_is_not_looked_up_over_that(self):
        with mock.patch.object(conservation, "look_up", return_value=self.found):
            conservation.record(self.rare)
        self.client.force_login(self.manager)
        url = reverse("edit_plant", args=[self.plant.pk])
        page = self.client.get(url)
        form = page.context["form"]
        self.assertEqual(form.initial["conservation_status"], "Critically Endangered")
        self.assertContains(page, "Also Endangered under Australia")
        sent = {name: "" if form.initial.get(name) is None else form.initial[name] for name in form.fields}
        self.client.post(url, {**sent, "conservation_status": "Endangered", "conservation_authority": "EPBC Act (Australia)"})
        taxon = Taxon.objects.get(pk=self.rare.pk)
        self.assertEqual((taxon.conservation_status, taxon.conservation_authority), ("Endangered", "EPBC Act (Australia)"))
        self.assertEqual((taxon.conservation_source, taxon.conservation_note), ("", "Set by hand."))
        # Saving again with nothing changed keeps the record of where it came from.
        Taxon.objects.filter(pk=self.rare.pk).update(conservation_note="Checked by the curator.")
        form = self.client.get(url).context["form"]
        sent = {name: "" if form.initial.get(name) is None else form.initial[name] for name in form.fields}
        self.client.post(url, sent)
        self.assertEqual(Taxon.objects.get(pk=self.rare.pk).conservation_note, "Checked by the curator.")

    def test_a_status_set_by_hand_before_any_lookup_stops_the_lookup(self):
        self.client.force_login(self.manager)
        url = reverse("edit_plant", args=[self.plant.pk])
        form = self.client.get(url).context["form"]
        self.assertContains(self.client.get(url), "Not looked up yet.")
        sent = {name: "" if form.initial.get(name) is None else form.initial[name] for name in form.fields}
        self.client.post(url, {**sent, "conservation_status": "Rare", "conservation_authority": "State list"})
        with mock.patch.object(conservation, "look_up", return_value=self.found) as asked:
            conservation.work([self.rare.pk])
        asked.assert_not_called()
        self.assertEqual(Taxon.objects.get(pk=self.rare.pk).conservation_status, "Rare")

    def test_a_status_from_a_spreadsheet_counts_as_set(self):
        from importlib import import_module
        from django.apps import apps
        Taxon.objects.filter(pk=self.rare.pk).update(conservation_status="CNPS 1B.2")
        import_module("collection.migrations.0013_conservation_listing").keep_what_was_set(apps, None)
        self.assertEqual(Taxon.objects.get(pk=self.rare.pk).conservation_checked, timezone.localdate())
        self.assertIsNone(Taxon.objects.get(pk=self.cultivar.pk).conservation_checked)

    # The staff page

    def test_the_conservation_page_lists_special_statuses_and_what_is_still_to_look_up(self):
        Taxon.objects.filter(pk=self.rare.pk).update(
            conservation_status="Critically Endangered", conservation_authority="IUCN Red List",
            conservation_source="https://www.iucnredlist.org/x", conservation_checked=timezone.localdate(),
        )
        Taxon.objects.filter(pk=self.hybrid.pk).update(conservation_status="Least Concern", conservation_checked=timezone.localdate())
        self.client.force_login(self.viewer)
        page = self.client.get(reverse("conservation"))
        self.assertEqual([name.full_name for name in page.context["listed"]], ["Wollemia nobilis"])
        self.assertContains(page, '<span class="status-danger">Critically Endangered</span>', html=True)
        self.assertContains(page, '<a href="https://www.iucnredlist.org/x" target="_blank" rel="noopener">IUCN Red List</a>', html=True)
        self.assertContains(page, "1 other name is listed as of no special concern")
        # The cultivar is still waiting; the genus-only name has no living plant, so it is not counted.
        self.assertContains(page, "1 name not looked up yet")
        self.assertContains(page, "Wollemia nobilis &#x27;Dwarf&#x27;")
        self.assertNotContains(page, "Look them up")  # looking up is for those who may change names
        self.assertEqual(self.client.post(reverse("conservation"), {"count": "5"}).status_code, 403)

    def test_the_button_starts_lookups_for_the_next_names(self):
        self.client.force_login(self.manager)
        with override_settings(CONSERVATION_LOOKUPS=True), mock.patch.dict("os.environ", {"ANTHROPIC_API_KEY": "x"}):
            self.assertContains(self.client.get(reverse("conservation")), "Look them up")
            with mock.patch.object(conservation, "start_batch", return_value=True) as start:
                page = self.client.post(reverse("conservation"), {"count": "2"}, follow=True)
        start.assert_called_once_with([self.hybrid.pk, self.rare.pk])  # the first two by name
        self.assertContains(page, "Looking up 2 names in the background, one at a time with a pause between")
        # Without a key the page says why there is no button.
        with mock.patch.dict("os.environ", {"ANTHROPIC_API_KEY": ""}):
            self.assertContains(self.client.get(reverse("conservation")), "needs an API key for Anthropic&#x27;s Claude")

    def test_each_name_listed_can_be_edited_or_looked_up_again(self):
        today = timezone.localdate()
        Taxon.objects.filter(pk=self.rare.pk).update(
            conservation_status="Critically Endangered", conservation_authority="IUCN Red List", conservation_checked=today,
        )
        Taxon.objects.filter(pk=self.hybrid.pk).update(
            conservation_status="Rare", conservation_note="Set by hand.", conservation_checked=today,
        )
        self.client.force_login(self.manager)
        with override_settings(CONSERVATION_LOOKUPS=True), mock.patch.dict("os.environ", {"ANTHROPIC_API_KEY": "x"}):
            page = self.client.get(reverse("conservation"))
        # Edit opens a plant of the name, and saving there comes back to this page.
        edit = f'<a href="{reverse("edit_plant", args=[self.plant.pk])}?next={reverse("conservation")}">Edit</a>'
        self.assertContains(page, edit, html=True)
        self.assertContains(self.client.get(f'{reverse("edit_plant", args=[self.plant.pk])}?next={reverse("conservation")}'),
                            f'name="next" value="{reverse("conservation")}"')
        self.assertContains(page, f'<input type="hidden" name="again" value="{self.rare.pk}">', html=True)
        self.assertContains(page, 'aria-label="Look up Wollemia nobilis again"')
        # A hybrid has no species to look up, so it is only edited.
        self.assertNotContains(page, f'name="again" value="{self.hybrid.pk}"')
        self.assertEqual(page.content.decode().count(">Edit</a>"), 2)
        # Where nothing can be looked up, there is Edit alone.
        page = self.client.get(reverse("conservation"))
        self.assertContains(page, ">Edit</a>")
        self.assertNotContains(page, 'name="again"')
        # Neither is for someone who may not change names.
        self.client.force_login(self.viewer)
        page = self.client.get(reverse("conservation"))
        self.assertNotContains(page, ">Edit</a>")
        self.assertNotContains(page, 'name="again"')
        self.assertEqual(self.client.post(reverse("conservation"), {"again": self.rare.pk}).status_code, 403)
        self.assertEqual(Taxon.objects.get(pk=self.rare.pk).conservation_checked, today)

    def test_looking_up_again_puts_the_species_back_in_the_queue_and_asks_afresh(self):
        today = timezone.localdate()
        Taxon.objects.filter(pk__in=[self.rare.pk, self.cultivar.pk]).update(
            conservation_status="Sujeta a protección especial", conservation_authority="Mexico NOM-059-SEMARNAT-2010",
            conservation_source="https://example.org/old", conservation_checked=today,
        )
        self.client.force_login(self.manager)
        with override_settings(CONSERVATION_LOOKUPS=True), mock.patch.dict("os.environ", {"ANTHROPIC_API_KEY": "x"}):
            with mock.patch.object(conservation, "start", return_value=True) as start:
                page = self.client.post(reverse("conservation"), {"again": self.rare.pk}, follow=True)
        # The cultivar goes with its species: left as looked up, it would hand the old answer back.
        start.assert_called_once_with([self.rare.pk, self.cultivar.pk])
        self.assertContains(page, "Looking up Wollemia nobilis again, in the background: about a minute.")
        self.assertContains(page, "Until then it says what it did: Sujeta a protección especial · Mexico NOM-059-SEMARNAT-2010.")
        # Both wait, saying what they said, and the row says so in place of the button.
        waiting = Taxon.objects.filter(pk__in=[self.rare.pk, self.cultivar.pk])
        self.assertEqual(
            set(waiting.values_list("conservation_status", "conservation_checked")), {("Sujeta a protección especial", None)},
        )
        self.assertContains(page, "In the queue", count=2)
        self.assertNotContains(page, 'name="again"')
        self.assertContains(page, "3 names not looked up yet")  # these two and the hybrid, never looked up
        # The service is asked once, and the cultivar takes its species' new answer.
        with mock.patch.object(conservation, "look_up", return_value=self.found) as look_up:
            conservation.work([self.rare.pk, self.cultivar.pk])
        look_up.assert_called_once()
        self.assertEqual(
            set(waiting.values_list("conservation_status", "conservation_authority", "conservation_source", "conservation_checked")),
            {("Critically Endangered", "IUCN Red List", "https://www.iucnredlist.org/species/34926/2857143", today)},
        )

    def test_a_second_lookup_that_fails_leaves_what_was_there(self):
        Taxon.objects.filter(pk=self.rare.pk).update(
            conservation_status="Endangered", conservation_authority="IUCN Red List", conservation_checked=timezone.localdate(),
        )
        self.client.force_login(self.manager)
        # Where lookups are not set up the name only goes back among those waiting.
        page = self.client.post(reverse("conservation"), {"again": self.rare.pk}, follow=True)
        self.assertContains(page, "Wollemia nobilis is back among the names not looked up.")
        self.assertContains(page, "Until then it says what it did: Endangered · IUCN Red List.")
        with mock.patch.object(conservation, "look_up", side_effect=conservation.LookupFailed("The service is busy.")):
            conservation.work([self.rare.pk])
        taxon = Taxon.objects.get(pk=self.rare.pk)
        self.assertEqual((taxon.conservation_status, taxon.conservation_authority), ("Endangered", "IUCN Red List"))
        self.assertIsNone(taxon.conservation_checked)  # still waiting, for the page's own button
        self.client.logout()
        self.assertContains(self.client.get(f"/p/{self.plant.pk}"), "<strong>Endangered</strong> · IUCN Red List")

    def test_only_a_species_on_the_page_is_looked_up_again(self):
        today = timezone.localdate()
        Taxon.objects.filter(pk__in=[self.hybrid.pk, self.genus.pk]).update(
            conservation_status="Rare", conservation_note="Set by hand.", conservation_checked=today,
        )
        self.client.force_login(self.manager)
        with mock.patch.object(conservation, "start") as start:
            hybrid = self.client.post(reverse("conservation"), {"again": self.hybrid.pk}, follow=True)
            # The genus has no living plant, so it is not on the page; nor is an id that is none.
            gone = self.client.post(reverse("conservation"), {"again": self.genus.pk}, follow=True)
            odd = self.client.post(reverse("conservation"), {"again": "not-a-name"}, follow=True)
        self.assertContains(hybrid, "is a hybrid or has no species, so there is nothing to look up. Change it with Edit.")
        self.assertContains(gone, "That name is not on this page any more.")
        self.assertContains(odd, "That name is not on this page any more.")
        start.assert_not_called()
        self.assertEqual(Taxon.objects.filter(conservation_status="Rare", conservation_checked=today).count(), 2)

    def test_a_lookup_asks_the_service_chosen_and_explains_a_failure(self):
        response = SimpleNamespace(model="test-model", usage=SimpleNamespace(input_tokens=1, output_tokens=1))
        ask = mock.Mock(return_value=(self.found, response))
        with mock.patch.dict(ai._ASK, {("anthropic", "search"): ask}), mock.patch.dict("os.environ", {"ANTHROPIC_API_KEY": "x"}):
            self.assertEqual(conservation.look_up("Wollemia nobilis", "Araucariaceae"), self.found)
            model, instructions, question, answer, searches = ask.call_args.args[1:]
            self.assertEqual(question, "What is the conservation status of Wollemia nobilis (Araucariaceae)?")
            self.assertEqual((answer, searches), (conservation.Finding, conservation.SEARCHES))
            ask.return_value = (None, response)
            with self.assertRaisesMessage(conservation.LookupFailed, "No answer came back"):
                conservation.look_up("Wollemia nobilis")
        with override_settings(AI_SERVICE="openai"), mock.patch.dict("os.environ", {"ANTHROPIC_API_KEY": "x"}):
            with self.assertRaisesMessage(conservation.LookupFailed, "not set up"):  # it has no key of its own
                conservation.look_up("Wollemia nobilis")

    def test_the_command_goes_through_the_names_and_carries_on_after_a_failure(self):
        out = io.StringIO()
        answers = [conservation.LookupFailed("The service is busy."), self.found]
        with mock.patch.dict("os.environ", {"ANTHROPIC_API_KEY": "x"}), mock.patch.object(conservation, "look_up", side_effect=answers):
            call_command("look_up_conservation", pause=0, stdout=out)
        text = out.getvalue()
        self.assertIn("3 names to look up.", text)
        self.assertIn("not a species", text)
        self.assertIn("Wollemia nobilis: not looked up. The service is busy.", text)
        self.assertIn("Wollemia nobilis 'Dwarf': Critically Endangered (IUCN Red List).", text)
        self.assertIn("1 could not be looked up.", text)

    def test_the_plant_page_shows_staff_where_it_came_from(self):
        self.client.force_login(self.viewer)
        self.assertContains(self.client.get(self.plant.get_absolute_url()), "not looked up yet")
        with mock.patch.object(conservation, "look_up", return_value=self.found):
            conservation.record(self.rare)
        page = self.client.get(self.plant.get_absolute_url())
        self.assertContains(page, '<span class="status-danger">Critically Endangered</span>', html=True)
        self.assertContains(page, "https://www.iucnredlist.org/species/34926/2857143")
        self.assertContains(page, "Assessed 2011.")


@override_settings(NUMBER_PREFIX="LR")
class EditRecordsSafetyTests(TestCase):
    """Edit records cannot delete a record from beside a box, and logins are protected."""

    @classmethod
    def setUpTestData(cls):
        cls.boss = User.objects.create_superuser("boss", password="x")
        cls.second = User.objects.create_superuser("second", password="x")
        cls.worker = user_with("worker", "change_plant")
        family = Family.objects.create(name="Araceae", group="monocot")
        taxon = Taxon.objects.create(full_name="Monstera deliciosa", botanical_name="Monstera deliciosa", family=family)
        accession = Accession.objects.create(
            year=2025, taxon=taxon, source=Source.objects.create(name="A nursery"),
        )
        cls.plant = Plant.objects.create(accession=accession, location=Location.objects.create(name="Bench 1"))
        cls.line = cls.plant.events.create(date=timezone.localdate(), kind="note", note="Repotted.", user=cls.second)

    def setUp(self):
        self.client.force_login(self.boss)

    def test_records_nothing_uses_can_be_found_and_deleted_together(self):
        used = {Accession: self.plant.accession, Source: self.plant.accession.source, Taxon: self.plant.accession.taxon,
                Family: self.plant.accession.taxon.family, Location: self.plant.location}
        empty = Accession.objects.create(year=2025, taxon=Taxon.objects.create(full_name="Gone"), source=Source.objects.create(name="Closed"))
        place = Location.objects.create(name="Glasshouse")
        shelf = Location.objects.create(name="Shelf", parent=place)  # so the glasshouse is in use, and the shelf is not

        def unused(model):
            page = self.client.get(reverse(f"admin:collection_{model._meta.model_name}_changelist"), {"use": "none"})
            return list(page.context["cl"].result_list)

        self.assertEqual((unused(Accession), unused(Location), unused(Family)), ([empty], [shelf], []))
        # A source and a name are in use until the empty accession is gone.
        self.assertEqual((unused(Source), unused(Taxon)), ([], []))
        address = reverse("admin:collection_accession_changelist") + "?use=none"
        ticked = {"action": "delete_selected", "_selected_action": [str(empty.pk)]}
        self.assertContains(self.client.post(address, ticked), "Are you sure")
        self.client.post(address, {**ticked, "post": "yes"})
        self.assertEqual([each.name for each in unused(Source)], ["Closed"])
        self.assertEqual([each.full_name for each in unused(Taxon)], ["Gone"])
        for model, record in used.items():
            self.assertIn(record, model.objects.all())

    def test_no_box_in_edit_records_has_a_delete_cross_beside_it(self):
        pages = [
            reverse("admin:collection_plant_change", args=[self.plant.pk]),
            reverse("admin:collection_accession_change", args=[self.plant.accession_id]),
            reverse("admin:collection_taxon_change", args=[self.plant.accession.taxon_id]),
            reverse("admin:collection_event_change", args=[self.line.pk]),
            reverse("admin:collection_location_add"),
            reverse("admin:collection_plant_add"),
            reverse("admin:auth_user_change", args=[self.worker.pk]),
        ]
        for address in pages:
            page = self.client.get(address)
            self.assertEqual(page.status_code, 200, address)
            self.assertNotContains(page, "delete-related", msg_prefix=address)
        # The pencil and the plus are still there, on a page that has boxes for records.
        plant_page = self.client.get(pages[0])
        self.assertContains(plant_page, "change-related")
        self.assertContains(plant_page, "add-related")

    def test_who_made_a_history_line_is_shown_and_cannot_be_chosen(self):
        page = self.client.get(reverse("admin:collection_plant_change", args=[self.plant.pk]))
        self.assertContains(page, "second")  # the name is there to read
        self.assertNotContains(page, 'name="events-0-user"')
        self.assertNotContains(page, "id_events-0-user")  # no box, so no pencil, plus or cross beside one
        page = self.client.get(reverse("admin:collection_event_change", args=[self.line.pk]))
        self.assertNotContains(page, 'name="user"')

    def test_a_line_added_in_edit_records_is_by_the_person_adding_it(self):
        address = reverse("admin:collection_plant_change", args=[self.plant.pk])
        form = self.client.get(address).context["adminform"].form
        sent = {name: "" if value is None else value for name, value in form.initial.items()}
        sent.update({
            "events-TOTAL_FORMS": "2", "events-INITIAL_FORMS": "1", "events-MIN_NUM_FORMS": "0", "events-MAX_NUM_FORMS": "1000",
            "events-0-id": str(self.line.pk), "events-0-plant": str(self.plant.pk),
            "events-0-date": self.line.date.isoformat(), "events-0-kind": "note", "events-0-result": "", "events-0-note": "Repotted.",
            "events-1-id": "", "events-1-plant": str(self.plant.pk),
            "events-1-date": timezone.localdate().isoformat(), "events-1-kind": "note", "events-1-result": "", "events-1-note": "Fed.",
        })
        response = self.client.post(address, sent)
        self.assertEqual(response.status_code, 302, getattr(response, "context", None) and response.context["adminform"].form.errors)
        self.assertEqual(self.plant.events.get(note="Fed.").user, self.boss)
        self.assertEqual(self.plant.events.get(note="Repotted.").user, self.second)  # an old line keeps its own

    def test_a_login_cannot_delete_itself(self):
        mine = reverse("admin:auth_user_delete", args=[self.boss.pk])
        self.assertEqual(self.client.get(mine).status_code, 403)
        self.assertEqual(self.client.post(mine, {"post": "yes"}).status_code, 403)
        # Not from the small window that a box for a record opens, either: the way it happened.
        self.assertEqual(self.client.post(mine + "?_to_field=id&_popup=1", {"post": "yes"}).status_code, 403)
        self.assertTrue(User.objects.filter(pk=self.boss.pk).exists())
        self.assertNotContains(self.client.get(reverse("admin:auth_user_change", args=[self.boss.pk])), "deletelink")
        # Another login can still be deleted, and its history lines stay, without the name.
        other = reverse("admin:auth_user_delete", args=[self.second.pk])
        self.assertEqual(self.client.get(other).status_code, 200)
        self.client.post(other, {"post": "yes"})
        self.assertFalse(User.objects.filter(pk=self.second.pk).exists())
        self.assertIsNone(Event.objects.get(pk=self.line.pk).user)

    def test_delete_selected_leaves_the_login_in_use_alone(self):
        listing = reverse("admin:auth_user_changelist")
        chosen = {"action": "delete_selected", "_selected_action": [str(self.boss.pk), str(self.worker.pk)], "post": "yes"}
        self.client.post(listing, chosen)
        self.assertTrue(User.objects.filter(pk=self.boss.pk).exists())
        self.assertTrue(User.objects.filter(pk=self.worker.pk).exists())  # refused as a whole
        self.client.post(listing, {**chosen, "_selected_action": [str(self.worker.pk)]})
        self.assertFalse(User.objects.filter(pk=self.worker.pk).exists())

    def test_the_last_administrator_cannot_be_deleted(self):
        from .admin import may_be_deleted
        self.assertTrue(may_be_deleted(self.second, by=self.boss))
        self.assertTrue(may_be_deleted(self.worker, by=self.boss))
        self.assertFalse(may_be_deleted(self.boss, by=self.boss))
        # With the other administrator switched off, the one left is the last.
        User.objects.filter(pk=self.second.pk).update(is_active=False)
        staff = user_with("clerk", "delete_user", "view_user", "change_user")
        self.assertFalse(may_be_deleted(self.boss, by=staff))
        self.client.force_login(staff)
        self.assertEqual(self.client.post(reverse("admin:auth_user_delete", args=[self.boss.pk]), {"post": "yes"}).status_code, 403)
        self.assertTrue(User.objects.filter(pk=self.boss.pk).exists())
        # An administrator who is switched off is not the last of anything, and may go.
        self.assertTrue(may_be_deleted(User.objects.get(pk=self.second.pk), by=staff))


@override_settings(NUMBER_PREFIX="LR")
class NoPositionTests(TestCase):
    """Where a phone is standing is no longer asked for or kept (2026-12-11)."""

    HERE = {"latitude": "37.335210", "longitude": "-121.881040", "accuracy": "4.6"}

    @classmethod
    def setUpTestData(cls):
        family = Family.objects.create(name="Araceae", group="monocot")
        taxon = Taxon.objects.create(full_name="Monstera deliciosa", botanical_name="Monstera deliciosa", family=family)
        cls.bench = Location.objects.create(name="Bench 1")
        cls.plant = Plant.objects.create(accession=Accession.objects.create(year=2025, taxon=taxon), location=cls.bench)
        cls.worker = user_with("worker", "add_event", "add_plant", "view_values")

    def setUp(self):
        self.client.force_login(self.worker)

    def test_no_page_asks_a_phone_where_it_is(self):
        for page in (
            self.client.get(self.plant.get_absolute_url()),
            self.client.get(reverse("check"), {"location": self.bench.pk}),
            self.client.get(reverse("add_plant"), {"name": "Monstera deliciosa"}),
        ):
            self.assertEqual(page.status_code, 200)
            for gone in ("geolocation", "data-position", "Record positions", "<dt>Position</dt>"):
                self.assertNotContains(page, gone)

    def test_a_position_sent_by_a_page_left_open_is_ignored(self):
        # A phone may still show a page loaded before this was taken out.
        page = self.client.post(reverse("plant_check", args=[self.plant.pk]), {"result": "present", **self.HERE}, follow=True)
        self.assertContains(page, f"{self.plant.number} recorded as present.")
        self.assertNotContains(page, "37.335")
        self.assertEqual(Plant.objects.get(pk=self.plant.pk).last_check_result, "present")

    def test_the_list_and_the_file_have_nothing_about_positions(self):
        page = self.client.get(reverse("plant_list"), {"missing": "position"})
        self.assertNotContains(page, "No position")
        import csv
        text = self.client.get(reverse("plant_list"), {"format": "csv"}).content.decode("utf-8-sig")
        header = next(csv.reader(io.StringIO(text)))
        self.assertEqual(header[-3:], ["Last Checked", "Notes", "UUID"])
        self.assertFalse({"Latitude", "Longitude", "Position Accuracy (m)"} & set(header))
        for model in (Plant, Location):
            self.assertFalse(
                {"latitude", "longitude", "gps_accuracy_m", "position_recorded"} & {f.name for f in model._meta.get_fields()}
            )


TWO_PARTS = (
    "Loc,Serial,Accession,Scientific Name,Common Name,Family,Group,Where Native,Date Acquired,"
    "Acquired From,Value,Conservation Status,California,Notes,,,\r\n"
    "12,1,2024-1,Coffea arabica,coffee,Rubiaceae,Eudicots,,,,,,,,,,\r\n"       # 2024-1 is taken
    "12,2,2024-5,Piper nigrum,,Piperaceae,Magnoliids,,,,,,,,,,\r\n"            # 2024-5 is free
    "SP,3,301,Quercus durata,leather oak,Fagaceae,Eudicots,California,2025,,,,endemic,,,,\r\n"  # a year only
    "SP,4,302,Quercus lobata,valley oak,Fagaceae,Eudicots,California,44140,,,,yes,,,,\r\n"      # days, as Excel counts
    "B,5,303,NO ID,,,,,,,,,,,,,\r\n"
    "B,6,304,NO ID,,,,,,,,,,,,,\r\n"
    "B,7,305,Carica papaya,papaya,Caricaceae,Eudicots,,,,,Least Concern (IUCN Red List),,,,,\r\n"
)


@override_settings(NUMBER_PREFIX="LR")
class SubcollectionTests(TestCase):
    """Two parts of one collection, LR and GH. A plant's letters say which it is in; the
    rest of its number is its own for good, so the parts share one run of numbers."""

    @classmethod
    def setUpTestData(cls):
        cls.taxon = Taxon.objects.create(full_name="Carica papaya")
        cls.mine = Subcollection.default()
        cls.glass = Subcollection.objects.create(name="Glasshouse", prefix="GH")
        cls.bench = Location.objects.create(name="Bench 1", kind="bench")
        Accession.objects.create(year=2024, serial=1, taxon=cls.taxon)  # LR2024-1, from an earlier year
        cls.accession = Accession.objects.create(year=2027, taxon=cls.taxon)
        cls.a, cls.b, cls.c = (
            Plant.objects.create(accession=cls.accession, label_exported_on=moment(2027, 3, 1, 9, 30)) for _ in range(3)
        )
        cls.editor = user_with("editor", "change_plant", "add_plant", "add_location", "view_values")
        cls.viewer = user_with("viewer")

    def setUp(self):
        self.client.force_login(self.editor)

    def test_a_plant_starts_where_its_accession_was_entered(self):
        self.assertEqual((self.mine.prefix, self.mine.name), ("LR", "LR"))
        self.assertEqual((self.a.subcollection, self.a.number), (self.mine, "LR2027-1/A"))

    def test_every_part_draws_its_numbers_from_the_same_run(self):
        theirs = Accession.objects.create(year=2027, prefix="GH", taxon=self.taxon)
        plant = Plant.objects.create(accession=theirs)
        self.assertEqual((theirs.number, plant.number, plant.subcollection), ("GH2027-2", "GH2027-2/A", self.glass))
        self.assertEqual(Accession.objects.create(year=2027, taxon=self.taxon).number, "LR2027-3")
        from django.db import IntegrityError, transaction
        with self.assertRaises(IntegrityError), transaction.atomic():
            Accession.objects.create(year=2027, serial=2, taxon=self.taxon)

    def test_a_number_once_given_is_not_given_again_under_other_letters(self):
        with override_settings(NUMBERS_MAY_CHANGE=True):
            from datetime import date
            later = Accession.objects.create(year=2027, serial=9, taxon=self.taxon)
            plant = Plant.objects.create(accession=later)
            later.date_acquired = date(2026, 3, 1)
            later.save()  # 2027-9 becomes 2026-1
        plant.refresh_from_db()
        self.assertEqual((plant.number, plant.former_numbers), ("LR2026-1/A", "LR2027-9/A"))
        self.assertEqual(Accession.objects.create(year=2027, prefix="GH", taxon=self.taxon).number, "GH2027-10")

    def test_a_transfer_changes_only_the_letters(self):
        event = self.a.transfer(self.glass, user=self.editor)
        self.a.refresh_from_db()
        self.assertEqual((self.a.number, self.a.subcollection, self.a.former_numbers),
                         ("GH2027-1/A", self.glass, "LR2027-1/A"))
        self.assertIsNone(self.a.label_exported_on)  # the label shows the number
        self.assertEqual(self.a.accession.number, "LR2027-1")  # where it was first entered
        self.assertEqual([(e.kind, e.user) for e in self.a.events.all()], [("transferred", self.editor)])
        self.assertEqual(event.note, "From LR to Glasshouse. Was LR2027-1/A; now GH2027-1/A.")
        # The others of its accession are untouched.
        self.b.refresh_from_db()
        self.assertEqual((self.b.number, self.b.label_exported_on), ("LR2027-1/B", moment(2027, 3, 1, 9, 30)))

    def test_a_transfer_is_undone_by_transferring_back(self):
        self.a.transfer(self.glass)
        self.a.transfer(self.mine)
        self.a.refresh_from_db()
        self.assertEqual((self.a.number, self.a.former_numbers), ("LR2027-1/A", "GH2027-1/A"))
        self.assertEqual(self.a.events.filter(kind="transferred").count(), 2)
        with self.assertRaises(ValueError):
            self.a.transfer(self.mine)

    def test_every_number_it_has_had_finds_it(self):
        self.a.transfer(self.glass)
        Plant.objects.create(accession=Accession.objects.create(year=2027, serial=7, taxon=self.taxon))
        for typed in ("GH2027-1/A", "gh2027-1a", "LR2027-1/A", "2027-1/A"):
            found = self.client.get(reverse("plant_list"), {"q": typed}).context["page"].object_list
            self.assertEqual(list(found), [self.a], typed)
        # The accession's number finds all its plants, whatever letters each has now.
        found = self.client.get(reverse("plant_list"), {"q": "LR2027-1"}).context["page"].object_list
        self.assertEqual(list(found), [self.a, self.b, self.c])

    def test_the_transfer_page(self):
        address = reverse("transfer_plant", args=[self.a.pk])
        self.assertContains(self.client.get(self.a.get_absolute_url(), follow=True), f'<a href="{address}">Transfer</a>', html=True)
        page = self.client.get(address)
        self.assertContains(page, "GH2027-1/A")
        self.assertContains(page, "LR2027-1/B")  # offered to go too
        response = self.client.post(address, {
            "to": str(self.glass.pk), "others": [str(self.b.pk)], "new_location": "Glasshouse > Bay 2",
            "note": "On loan for the spring course.",
        }, follow=True)
        self.assertContains(response, "2 plants are now in Glasshouse: GH2027-1/A, GH2027-1/B.")
        self.a.refresh_from_db(), self.b.refresh_from_db(), self.c.refresh_from_db()
        self.assertEqual([self.a.number, self.b.number, self.c.number], ["GH2027-1/A", "GH2027-1/B", "LR2027-1/C"])
        self.assertEqual(self.a.location.path, "Glasshouse > Bay 2")
        event = self.b.events.get()
        self.assertEqual((event.kind, event.user), ("transferred", self.editor))
        self.assertIn("Moved from no recorded location to Glasshouse > Bay 2. On loan for the spring course.", event.note)
        # Its own page says where it belongs, and which accession it came in with.
        for page in (self.client.get(self.a.get_absolute_url(), follow=True), as_reader(self.a)):
            self.assertContains(page, "<dt>Subcollection</dt>")
            self.assertContains(page, "accession LR2027-1")

    def test_only_someone_who_may_change_plants_can_transfer(self):
        self.client.force_login(self.viewer)
        address = reverse("transfer_plant", args=[self.a.pk])
        self.assertNotContains(self.client.get(self.a.get_absolute_url()), address)
        self.assertEqual(self.client.post(address, {"to": str(self.glass.pk)}).status_code, 403)
        self.a.refresh_from_db()
        self.assertEqual(self.a.number, "LR2027-1/A")

    def test_plants_added_from_a_transferred_plant_join_it(self):
        self.a.transfer(self.glass)
        self.client.post(reverse("add_to_accession", args=[self.a.pk]), {"count": 1, "origin": "propagated"})
        new = Plant.objects.get(propagated_from=self.a)
        self.assertEqual((new.number, new.subcollection), ("GH2027-1/D", self.glass))

    def test_the_list_can_be_narrowed_to_one_part_and_the_file_says_which(self):
        self.a.transfer(self.glass)
        page = self.client.get(reverse("plant_list"), {"sub": str(self.glass.pk)})
        self.assertEqual(list(page.context["page"].object_list), [self.a])
        self.assertContains(page, "Any subcollection")
        self.assertEqual(self.client.get(reverse("plant_list"), {"sub": "nonsense"}).context["total"], 0)
        import csv
        text = self.client.get(reverse("plant_list"), {"format": "csv"}).content.decode("utf-8-sig")
        rows = {row["Number"]: row for row in csv.DictReader(io.StringIO(text))}
        self.assertEqual((rows["GH2027-1/A"]["Subcollection"], rows["LR2027-1/B"]["Subcollection"]), ("Glasshouse", "LR"))

    def test_a_collection_all_of_a_piece_is_not_asked_about_parts(self):
        self.glass.delete()
        page = self.client.get(reverse("plant_list"))
        self.assertNotContains(page, "subcollection")
        self.assertNotContains(self.client.get(self.a.get_absolute_url(), follow=True), "Transfer")
        self.assertNotIn("Subcollection", self.client.get(reverse("plant_list"), {"format": "csv"}).content.decode())
        self.assertNotContains(self.client.get(reverse("labels")), "Labels for")
        build_sample_checklist()
        form = self.client.get(reverse("add_plant"), {"name": "Carica papaya"}).context["form"]
        self.assertNotIn("subcollection", form.fields)
        nowhere = self.client.get(reverse("transfer_plant", args=[self.a.pk]))
        self.assertRedirects(nowhere, self.a.get_absolute_url(), fetch_redirect_response=False)

    def test_add_plant_asks_which_part_and_remembers(self):
        build_sample_checklist()
        page = self.client.get(reverse("add_plant"), {"name": "Carica papaya"})
        form = page.context["form"]
        self.assertEqual(form.initial["subcollection"], self.mine.pk)  # this computer's own, to begin with
        data = {k: ("" if v is None else v) for k, v in form.initial.items()}
        data.update(subcollection=str(self.glass.pk), legacy_number="2")
        self.client.post(reverse("add_plant"), data)
        plant = Plant.objects.order_by("created").last()
        self.assertEqual((plant.number, plant.accession.number, plant.subcollection),
                         (f"GH{timezone.localdate().year}-1/A", f"GH{timezone.localdate().year}-1", self.glass))
        again = self.client.get(reverse("add_plant"), {"name": "Carica papaya"}).context["form"]
        self.assertEqual(again.initial["subcollection"], self.glass.pk)

    def test_labels_are_made_for_one_part_at_a_time(self):
        Plant.objects.update(label_exported_on=None)
        Accession.objects.update(date_unknown=True)  # no dates to wait for, so no label is held back
        self.a.transfer(self.glass)
        self.a.location = self.bench
        self.a.save()
        self.assertContains(self.client.get(reverse("labels")), "3 of 3 plants need a label")
        page = self.client.get(reverse("labels"), {"sub": str(self.glass.pk)}, follow=True)  # remembered
        self.assertContains(page, "1 of 1 plants in Glasshouse need a label")
        self.client.post(reverse("labels"), {"action": "export", "sub": str(self.glass.pk), "location": str(self.bench.pk)})
        self.assertEqual(list(Plant.objects.filter(label_exported_on__isnull=False)), [self.a])
        # The plants nobody has placed yet can be asked for by themselves.
        Plant.objects.filter(pk=self.b.pk).update(location=self.bench)
        self.assertContains(self.client.get(reverse("labels"), {"sub": str(self.mine.pk)}, follow=True), "No location recorded (1)")
        self.client.post(reverse("labels"), {"action": "export", "sub": str(self.mine.pk), "location": "none"})
        self.assertEqual(list(Plant.objects.filter(label_exported_on__isnull=True)), [self.b])
        # Say the two parts' labels were made at the very same moment, some minutes ago.
        Plant.objects.filter(label_exported_on__isnull=False).update(
            label_exported_on=timezone.now().replace(microsecond=0) - timedelta(minutes=5)
        )
        self.client.post(reverse("labels"), {"action": "export", "sub": str(self.mine.pk)})
        self.assertFalse(Plant.objects.filter(label_exported_on__isnull=True).exists())
        # They are still two files: one for each colour of label.
        file = lambda part, plant: self.client.get(  # noqa: E731
            reverse("labels"), {"download": label_file_of(plant), "sub": str(part.pk)}
        ).content.decode("utf-8-sig")
        self.assertIn("GH2027-1/A", file(self.glass, self.a))
        self.assertNotIn("LR2027-1/", file(self.glass, self.a))
        self.assertIn("LR2027-1/C", file(self.mine, self.c))
        self.assertNotIn("GH2027-1/A", file(self.mine, self.c))
        # And the labels made later for the one part are a third: each making is its own file.
        self.assertNotIn("LR2027-1/B", file(self.mine, self.c))
        self.assertEqual(file(self.mine, self.b).count("2027-1/"), 1)
        self.assertIn("LR2027-1/B", file(self.mine, self.b))
        self.client.post(reverse("labels"), {"action": "undo", "file": label_file_of(self.a), "sub": str(self.glass.pk)})
        self.assertEqual(list(Plant.objects.filter(label_exported_on__isnull=True)), [self.a])

    def test_the_value_report_says_what_each_part_is_worth(self):
        Plant.objects.filter(pk=self.a.pk).update(value=Decimal("40"))
        Plant.objects.filter(pk=self.b.pk).update(value=Decimal("15"))
        self.a.refresh_from_db()
        self.a.transfer(self.glass)
        page = self.client.get(reverse("value_report"))
        self.assertContains(page, "By subcollection")
        self.assertEqual(
            {row["label"]: (row["plants"], row["total"]) for row in page.context["by_subcollection"]},
            {"Glasshouse": (1, Decimal("40")), "LR": (2, Decimal("15"))},
        )

    def test_letters_are_letters(self):
        from django.core.exceptions import ValidationError
        part = Subcollection(name="Orchard", prefix=" or ")
        part.full_clean()
        self.assertEqual(part.prefix, "OR")
        for wrong in ("G2", "MAR", "LR"):  # not letters; a month to a spreadsheet; taken
            with self.assertRaises(ValidationError, msg=wrong):
                Subcollection(name="Wrong", prefix=wrong).full_clean()

    def test_the_editing_screens(self):
        self.client.force_login(User.objects.create_superuser("boss", password="x"))
        self.assertContains(self.client.get(reverse("admin:collection_subcollection_changelist")), "Glasshouse")
        # Letters that are on labels are not changed here; a part with no plants can be set up freely.
        used = self.client.get(reverse("admin:collection_subcollection_change", args=[self.mine.pk]))
        self.assertNotIn("prefix", used.context["adminform"].form.fields)
        empty = self.client.get(reverse("admin:collection_subcollection_change", args=[self.glass.pk]))
        self.assertIn("prefix", empty.context["adminform"].form.fields)
        # A plant changes hands on its own page, where the history is written.
        plant = self.client.get(reverse("admin:collection_plant_change", args=[self.a.pk]))
        self.assertNotIn("subcollection", plant.context["adminform"].form.fields)
        self.assertContains(plant, "LR")

    def test_set_prefix_renames_the_part_and_its_numbers(self):
        self.a.transfer(self.glass)
        call_command("set_prefix", "pal", was="gh", stdout=io.StringIO())
        self.a.refresh_from_db(), self.b.refresh_from_db(), self.glass.refresh_from_db()
        self.assertEqual((self.glass.prefix, self.glass.name), ("PAL", "Glasshouse"))
        self.assertEqual((self.a.number, self.b.number, self.a.accession.number), ("PAL2027-1/A", "LR2027-1/B", "LR2027-1"))
        self.a.save()  # and the number is what the plant would be given anyway
        self.assertEqual(self.a.number, "PAL2027-1/A")
        from django.core.management.base import CommandError
        with self.assertRaises(CommandError):
            call_command("set_prefix", "LR", was="PAL", stdout=io.StringIO())

    # Bringing in a spreadsheet beside the plants already there

    def add(self, **options):
        options.setdefault("places", {"12": "Glasshouse > Room 12", "sp": "Glasshouse > Small Patio"})
        return run_import(write_csv(TWO_PARTS, "utf-8"), add=True, subcollection="gh", import_year=2027, **options)

    def test_a_spreadsheet_is_added_beside_the_plants_already_there(self):
        before = list(Plant.objects.order_by("number").values_list("number", "updated"))
        with self.assertRaises(ImportProblem):
            run_import(write_csv(TWO_PARTS, "utf-8"), subcollection="GH")  # neither adding nor replacing
        report = self.add()
        self.assertEqual((report.plants, report.accessions, report.subcollection), (7, 7, "GH · Glasshouse"))
        self.assertEqual(list(Plant.objects.filter(subcollection=self.mine).order_by("number").values_list("number", "updated")), before)
        number = lambda legacy: Plant.objects.get(legacy_number=legacy).number  # noqa: E731
        # 2024-1 is one of ours, so that plant takes the next free number in the same year;
        # 2024-5 was free and is kept. The old numbers stay, to find the pots by.
        self.assertEqual((number("2024-1"), number("2024-5")), ("GH2024-6/A", "GH2024-5/A"))
        self.assertEqual(report.taken, [("2024-1", "2024-6")])
        self.assertEqual(report.kept_numbers, 1)
        self.assertEqual(Plant.objects.get(legacy_number="2024-5").accession.number, "GH2024-5")
        # A year alone is no date, but says which year's number to give; Excel's day count is a date.
        oak = Plant.objects.get(legacy_number="301")
        self.assertEqual((oak.number, oak.accession.date_acquired, oak.extra["Date Acquired"]), ("GH2025-1/A", None, "2025"))
        self.assertEqual(Plant.objects.get(legacy_number="302").accession.date_acquired.isoformat(), "2020-11-05")
        # With no year at all, the year the import was told.
        self.assertEqual(number("305"), "GH2027-4/A")
        self.assertTrue(all("could not read" not in warning for warning in report.warnings), report.warnings)
        self.assertEqual(report.extra_columns, [])  # the unnamed columns at the right are not kept

    def test_location_codes_go_where_they_are_told(self):
        report = self.add()
        self.assertEqual(Plant.objects.get(legacy_number="2024-5").location.path, "Glasshouse > Room 12")
        self.assertEqual(Plant.objects.get(legacy_number="301").location.path, "Glasshouse > Small Patio")
        self.assertEqual(Plant.objects.get(legacy_number="305").location.path, "Greenhouse > B")  # not told
        self.assertEqual(report.places["B"], "Greenhouse > B")
        self.assertEqual(Location.objects.filter(name="Glasshouse").count(), 1)

    def test_plants_nobody_has_named_are_not_taken_for_one_accession(self):
        self.add()
        unnamed = Plant.objects.filter(accession__taxon__full_name="NO ID")
        self.assertEqual(unnamed.count(), 2)
        self.assertEqual(unnamed.values("accession").distinct().count(), 2)

    def test_a_name_already_here_is_shared_and_only_its_gaps_are_filled(self):
        self.add()
        papaya = Plant.objects.get(legacy_number="305").accession.taxon
        self.assertEqual(papaya, self.taxon)
        self.taxon.refresh_from_db()
        self.assertEqual(self.taxon.common_name, "papaya")
        # The status in the file is what the file says, not the status: the name is still to look up.
        self.assertEqual(self.taxon.conservation_claimed, "Least Concern (IUCN Red List)")
        self.assertEqual((self.taxon.conservation_status, self.taxon.conservation_checked), ("", None))
        oak = Taxon.objects.get(full_name="Quercus durata")
        self.assertEqual((oak.california_native, oak.california_endemic), (True, True))  # endemic is native too
        self.assertNotIn("California", Plant.objects.get(legacy_number="301").extra)
        valley = Taxon.objects.get(full_name="Quercus lobata")
        self.assertEqual((valley.california_native, valley.california_endemic), (True, False))

    def test_a_california_native_says_so_on_its_public_page(self):
        self.add()
        self.client.logout()
        page = lambda legacy: self.client.get(f"/p/{Plant.objects.get(legacy_number=legacy).pk}")  # noqa: E731
        self.assertContains(page("301"), "<dt>California</dt><dd>Endemic: it grows wild nowhere else</dd>", html=True)
        self.assertContains(page("302"), "<dt>California</dt><dd>Native</dd>", html=True)
        self.assertNotContains(page("2024-5"), "California")  # not native, or not known: nothing is said
        # The list as a file says which, and reading the file back would understand it.
        self.client.force_login(self.editor)
        import csv
        text = self.client.get(reverse("plant_list"), {"format": "csv"}).content.decode("utf-8-sig")
        said = {row["Old Number"]: row["California Native"] for row in csv.DictReader(io.StringIO(text))}
        self.assertEqual((said["301"], said["302"], said["2024-5"]), ("endemic", "yes", ""))
        # Ticking endemic by hand makes the name native as well.
        papaya = Taxon.objects.create(full_name="Dudleya stolonifera", california_endemic=True)
        self.assertTrue(papaya.california_native)

    def test_a_trial_saves_nothing_and_unknown_letters_are_refused(self):
        counts = lambda: (Plant.objects.count(), Location.objects.count(), Taxon.objects.count(), Subcollection.objects.count())  # noqa: E731
        before = counts()
        report = self.add(dry_run=True)
        self.assertEqual((report.plants, counts()), (7, before))
        with self.assertRaises(ImportProblem):
            run_import(write_csv(TWO_PARTS, "utf-8"), add=True, subcollection="ZZ")
        with self.assertRaises(ImportProblem):
            run_import(write_csv(TWO_PARTS, "utf-8"), add=True, replace=True)
        self.assertEqual(counts(), before)

    def test_the_command_takes_the_same_choices(self):
        out = io.StringIO()
        call_command(
            "import_csv", write_csv(TWO_PARTS, "utf-8"), "--add", "--subcollection", "GH", "--year", "2027",
            "--place", "12=Glasshouse > Room 12", "--dry-run", stdout=out,
        )
        said = out.getvalue()
        self.assertIn("Subcollection: GH · Glasshouse.", said)
        self.assertIn("2024-1 is now 2024-6", said)
        self.assertIn("12 is Glasshouse > Room 12", said)
        self.assertIn("Dry run: nothing was saved.", said)
        self.assertEqual(Plant.objects.count(), 3)


class SubcollectionMigrationTests(TransactionTestCase):
    """The update that brings subcollections in must not change a single number."""

    def test_every_plant_is_placed_by_its_letters_and_keeps_its_number(self):
        from django.db import connection
        from django.db.migrations.executor import MigrationExecutor

        before, after = [("collection", "0014_position_recorded")], [("collection", "0015_subcollections")]
        executor = MigrationExecutor(connection)
        executor.migrate(before)
        old = executor.loader.project_state(before).apps
        taxon = old.get_model("collection", "Taxon").objects.create(full_name="Carica papaya")
        made = {}
        for prefix, year, serial in (("LR", 2026, 1), ("LR", 2026, 2), ("", 2025, 1)):
            number = f"{prefix}{year}-{serial}"
            accession = old.get_model("collection", "Accession").objects.create(
                prefix=prefix, year=year, serial=serial, number=number, taxon=taxon,
            )
            for suffix, letter in ((1, "A"), (2, "B")):
                plant = old.get_model("collection", "Plant").objects.create(
                    accession=accession, suffix=suffix, number=f"{number}/{letter}",
                )
                made[plant.pk] = (plant.number, prefix)
        try:
            executor = MigrationExecutor(connection)
            executor.migrate(after)
            # Read through the tables as they were then: a plant has gained fields since.
            then = executor.loader.project_state(after).apps
            self.assertEqual(
                {
                    plant.pk: (plant.number, plant.subcollection.prefix)
                    for plant in then.get_model("collection", "Plant").objects.select_related("subcollection")
                },
                made,
            )
            self.assertEqual(
                sorted(then.get_model("collection", "Subcollection").objects.values_list("prefix", "name")),
                [("", "Collection"), ("LR", "LR")],
            )
        finally:
            MigrationExecutor(connection).migrate(MigrationExecutor(connection).loader.graph.leaf_nodes())


class PublicStructureTests(TestCase):
    """What a visitor who is not logged in is shown, and how it is laid out for a screen reader."""

    def test_an_address_that_leads_nowhere_does_not_lead_a_visitor_to_the_login(self):
        for address in ("/nothing-here", "/collection/nothing-here/", "/p/x/photos/00000000-0000-4000-8000-000000000000/full.jpg"):
            page = self.client.get(address)
            self.assertEqual(page.status_code, 404, address)
            self.assertTemplateUsed(page, "collection/public_404.html")
            self.assertContains(page, "That page does not exist", status_code=404)
            # The only link is the one to the front page.
            self.assertNotContains(page, 'href="/collection', status_code=404)
            self.assertNotContains(page, "Log in", status_code=404)

    def test_someone_logged_in_is_offered_the_way_back(self):
        self.client.force_login(user_with("viewer"))
        page = self.client.get("/collection/nothing-here/")
        self.assertTemplateUsed(page, "404.html")
        self.assertContains(page, "Go to the list of plants", status_code=404)

    def test_the_public_pages_mark_their_main_part(self):
        plant = Plant.objects.create(accession=Accession.objects.create(taxon=Taxon.objects.create(full_name="Carica papaya")))
        for address in ("/", f"/p/{plant.pk}", "/p/not-a-code"):
            html = self.client.get(address).content.decode()
            self.assertEqual((html.count("<main"), html.count("</main>")), (1, 1), address)
        # On a plant's page the name is in the main part and the link home is outside it. The tag
        # line belongs to the front page alone, so nothing follows the main part.
        html = self.client.get(f"/p/{plant.pk}").content.decode()
        main = html[html.index("<main"):html.index("</main>")]
        self.assertIn("<h1>", main)
        self.assertNotIn('class="brand"', main)
        self.assertLess(html.index("<header"), html.index("<main"))
        self.assertNotIn("<footer", html)
        self.assertNotIn("accounted for", html)


class SpreadsheetStatusTests(TestCase):
    """A conservation status that comes in with a spreadsheet is not taken on trust: it is
    kept as what the spreadsheet said, and the name is looked up like any other."""

    FILE = (
        "Accession,Scientific Name,Family,Conservation Status\r\n"
        "1,Aloe polyphylla,Asphodelaceae,Endangered (IUCN Red List)\r\n"
        "2,Berberis nevinii,Berberidaceae,Endangered (US ESA)\r\n"
        "3,Brugmansia sanguinea,Solanaceae,Extinct in the Wild (IUCN Red List)\r\n"
        "4,Zamia furfuracea,Zamiaceae,\r\n"
        "5,Abutilon palmeri,Malvaceae,\r\n"
    )

    @classmethod
    def setUpTestData(cls):
        run_import(write_csv(cls.FILE, "utf-8"))
        cls.aloe, cls.berberis, cls.brugmansia, cls.zamia, cls.abutilon = (
            Taxon.objects.get(full_name=name) for name in
            ("Aloe polyphylla", "Berberis nevinii", "Brugmansia sanguinea", "Zamia furfuracea", "Abutilon palmeri")
        )
        cls.manager = user_with("manager", "change_taxon", "change_plant", "change_accession")

    def found(self, taxon, status, authority="IUCN Red List", note="Assessed 2020."):
        with mock.patch.object(conservation, "look_up", return_value=finding(status, authority, "https://example.org/x", note)):
            conservation.record(taxon)
        taxon.refresh_from_db()

    def test_the_import_keeps_what_the_file_said_and_leaves_the_name_to_be_looked_up(self):
        self.assertEqual(
            [(t.conservation_claimed, t.conservation_status, t.conservation_checked) for t in (self.aloe, self.berberis, self.zamia)],
            [("Endangered (IUCN Red List)", "", None), ("Endangered (US Endangered Species Act)", "", None), ("", "", None)],
        )
        # Nothing unchecked reaches the public page.
        plant = Plant.objects.get(accession__taxon=self.brugmansia)
        self.assertNotContains(self.client.get(f"/p/{plant.pk}"), "Extinct")
        # Staff see that it is waiting, and what the file said.
        self.client.force_login(self.manager)
        self.assertContains(self.client.get(plant.get_absolute_url(), follow=True), "not looked up yet · the spreadsheet said Extinct in the Wild (IUCN Red List)")

    def test_those_names_are_looked_up_before_the_others(self):
        waiting = Taxon.objects.filter(conservation_checked__isnull=True)
        self.assertEqual(
            [name.full_name for name in conservation.in_turn(waiting)],
            ["Aloe polyphylla", "Berberis nevinii", "Brugmansia sanguinea", "Abutilon palmeri", "Zamia furfuracea"],
        )
        self.client.force_login(self.manager)
        with override_settings(CONSERVATION_LOOKUPS=True), mock.patch.dict("os.environ", {"ANTHROPIC_API_KEY": "x"}):
            page = self.client.get(reverse("conservation"))
            self.assertContains(page, "3 of them came with a status in a spreadsheet. Those are not taken on trust: they are looked up first.")
            with mock.patch.object(conservation, "start_batch", return_value=True) as start:
                self.client.post(reverse("conservation"), {"count": "5"})
        self.assertEqual(start.call_args.args[0][:3], [self.aloe.pk, self.berberis.pk, self.brugmansia.pk])
        out = io.StringIO()
        with mock.patch.dict("os.environ", {"ANTHROPIC_API_KEY": "x"}), mock.patch.object(conservation, "record", side_effect=lambda taxon: taxon.full_name) as record:
            call_command("look_up_conservation", limit=2, pause=0, stdout=out)
        self.assertEqual([call.args[0] for call in record.call_args_list], [self.aloe, self.berberis])

    def test_what_was_looked_up_is_the_status_and_what_the_file_said_is_kept(self):
        self.found(self.aloe, "Endangered")                          # as the file said
        self.found(self.brugmansia, "", "", "No assessment found.")  # the file said extinct in the wild
        self.assertEqual((self.aloe.conservation_status, self.aloe.conservation_claimed), ("Endangered", "Endangered (IUCN Red List)"))
        self.assertEqual((self.brugmansia.conservation_status, self.brugmansia.conservation_claimed), ("", "Extinct in the Wild (IUCN Red List)"))
        self.client.force_login(self.manager)
        page = self.client.get(reverse("conservation"))
        self.assertEqual([name.full_name for name in page.context["listed"]], ["Aloe polyphylla"])
        # One spreadsheet status is still to check; once none is, nothing is said of spreadsheets.
        self.assertContains(page, "1 of them came with a status in a spreadsheet")
        self.found(self.berberis, "Endangered", "US Endangered Species Act")
        self.assertNotContains(self.client.get(reverse("conservation")), "spreadsheet")

    def test_the_page_colours_a_status_as_the_public_page_does(self):
        self.found(self.aloe, "Endangered")
        self.found(self.berberis, "Vulnerable")
        self.found(self.zamia, "Least Concern")
        self.client.force_login(self.manager)
        page = self.client.get(reverse("conservation"))
        self.assertContains(page, '<span class="status-danger">Endangered</span>', html=True)  # red
        self.assertContains(page, '<span class="status-watch">Vulnerable</span>', html=True)   # yellow
        self.assertNotContains(page, "Least Concern")  # no special status, so not listed
        for taxon, shown in ((self.aloe, "danger"), (self.berberis, "watch")):
            plant = Plant.objects.get(accession__taxon=taxon)
            self.assertContains(self.client.get(f"/p/{plant.pk}?view=public"), f'class="status {shown}"')

    def test_a_status_with_its_authority_in_brackets_is_taken_apart(self):
        from .models import split_listing
        self.assertEqual(split_listing("Endangered (IUCN Red List)"), ("Endangered", "IUCN Red List"))
        self.assertEqual(split_listing("Extinct in the  Wild (IUCN Red List) "), ("Extinct in the Wild", "IUCN Red List"))
        self.assertEqual(split_listing("Endangered (US ESA)"), ("Endangered", "US Endangered Species Act"))
        # Left alone: nothing in brackets, or an authority given separately already.
        self.assertEqual(split_listing("CNPS 1B.2"), ("CNPS 1B.2", ""))
        self.assertEqual(split_listing("Rare (in the wild)", "State list"), ("Rare (in the wild)", "State list"))
        self.assertEqual(split_listing(""), ("", ""))

    def test_the_edit_page_takes_one_apart_too(self):
        plant = Plant.objects.get(accession__taxon=self.zamia)
        self.client.force_login(self.manager)
        address = reverse("edit_plant", args=[plant.pk])
        data = {k: ("" if v is None else v) for k, v in self.client.get(address).context["form"].initial.items()}
        data.update(conservation_status="Vulnerable (IUCN Red List)", conservation_authority="")
        self.client.post(address, data)
        self.zamia.refresh_from_db()
        self.assertEqual((self.zamia.conservation_status, self.zamia.conservation_authority), ("Vulnerable", "IUCN Red List"))

    def test_the_list_as_a_file_gives_the_authority_in_a_column_of_its_own(self):
        self.found(self.aloe, "Endangered")
        self.client.force_login(self.manager)
        import csv
        text = self.client.get(reverse("plant_list"), {"format": "csv"}).content.decode("utf-8-sig")
        rows = {row["Scientific Name"]: row for row in csv.DictReader(io.StringIO(text))}
        self.assertEqual((rows["Aloe polyphylla"]["Conservation Status"], rows["Aloe polyphylla"]["Listed By"]), ("Endangered", "IUCN Red List"))
        self.assertEqual(rows["Brugmansia sanguinea"]["Conservation Status"], "")  # not looked up, so nothing is claimed


class BriefStatusMigrationTests(TransactionTestCase):
    def test_statuses_and_authorities_explained_at_length_lose_the_explanation(self):
        from django.db import connection
        from django.db.migrations.executor import MigrationExecutor

        before, after = [("collection", "0018_conservation_claimed")], [("collection", "0019_brief_conservation")]
        executor = MigrationExecutor(connection)
        executor.migrate(before)
        old = executor.loader.project_state(before).apps.get_model("collection", "Taxon")
        today = timezone.localdate()
        # As a wordy lookup left it: cut off at the field's hundred characters.
        old.objects.create(
            full_name="Lewisia cantelovii", conservation_checked=today, conservation_note="CNPS, 2024.",
            conservation_status="1B.2 (Rare, Threatened or Endangered in California and Elsewhere; Moderately threatened in Californi",
            conservation_authority="California Rare Plant Rank (CNPS Inventory of Rare Plants)",
            conservation_source="https://rareplants.cnps.org/Plants/Details/?taxon=Lewisia+cantelovii",
        )
        old.objects.create(
            full_name="Dionaea muscipula", conservation_status="Vulnerable", conservation_checked=today,
            conservation_authority="Florida Regulated Plant Index (State of Florida endangered plant list)",
        )
        # Short enough, brackets or not, and long with no brackets: left exactly as they are.
        old.objects.create(
            full_name="Aloe polyphylla", conservation_status="Apparently Secure (G4)", conservation_checked=today,
            conservation_authority="Red List of South African Plants (SANBI)",
        )
        old.objects.create(
            full_name="Rare thing", conservation_status="Presumed extinct in the wild since the flood of 1998", conservation_checked=today,
        )
        old.objects.create(full_name="Plain thing")
        try:
            MigrationExecutor(connection).migrate(after)
            self.assertEqual(
                {t.full_name: (t.conservation_status, t.conservation_authority) for t in Taxon.objects.all()},
                {
                    "Lewisia cantelovii": ("1B.2", "California Rare Plant Rank"),
                    "Dionaea muscipula": ("Vulnerable", "Florida Regulated Plant Index"),
                    "Aloe polyphylla": ("Apparently Secure (G4)", "Red List of South African Plants (SANBI)"),
                    "Rare thing": ("Presumed extinct in the wild since the flood of 1998", ""),
                    "Plain thing": ("", ""),
                },
            )
            lewisia = Taxon.objects.get(full_name="Lewisia cantelovii")
            # Nothing else about the name is touched.
            self.assertEqual(
                (lewisia.conservation_note, lewisia.conservation_checked, lewisia.conservation_source),
                ("CNPS, 2024.", today, "https://rareplants.cnps.org/Plants/Details/?taxon=Lewisia+cantelovii"),
            )
        finally:
            MigrationExecutor(connection).migrate(MigrationExecutor(connection).loader.graph.leaf_nodes())


class FitLabelNamesTests(TestCase):
    """The command for after the number of characters that fit on a label is raised."""

    def setUp(self):
        self.part = Subcollection.objects.create(name="Big house", prefix="BH")
        self.made = moment(2026, 12, 1)
        self.fits = self.plant("Pinguicula laueana 'Crimson Flame'", "P. laueana 'Crimson Flame'")                # 34
        self.second = self.plant(self.fits.accession, labelled=False)
        self.gone = self.plant(self.fits.accession, status="dead")
        self.exactly = self.plant("Nepenthes ventricosa 'Red Giant' XXL", "N. ventricosa 'Red Giant'")            # 36
        self.long = self.plant("Tillandsia xerographica 'Silver Queen'", "T. xerographica 'Silver Queen'")       # 38
        self.doubted = self.plant("Pinguicula moranensis 'Huahuapan'", "P. moranensis 'Huahuapan'", doubt="cf.")  # 33 + 6
        self.plain = self.plant("Carica papaya var. cundinamarcensis", "")                                         # 35

    def plant(self, name, short="", doubt="", labelled=True, status="alive"):
        accession = name
        if isinstance(name, str):
            taxon = Taxon.objects.create(full_name=name, label_name=short)
            accession = Accession.objects.create(taxon=taxon, id_qualifier=doubt)
        plant = Plant.objects.create(accession=accession, subcollection=self.part, status=status)
        Plant.objects.filter(pk=plant.pk).update(label_exported_on=self.made if labelled else None)
        return plant

    def found(self):
        plants = Plant.objects.select_related("accession__taxon")
        return {plant.pk: (plant.accession.taxon.label_name, plant.label_exported_on) for plant in plants}

    def run_command(self, *options):
        out = io.StringIO()
        call_command("fit_label_names", *options, stdout=out)
        return out.getvalue()

    def test_without_save_it_reports_and_changes_nothing(self):
        before = self.found()
        told = self.run_command()
        self.assertEqual(self.found(), before)
        self.assertIn("36 characters of a name fit on a label.", told)
        self.assertIn("Pinguicula laueana 'Crimson Flame' (34), printed until now as P. laueana 'Crimson Flame': 1 label to make again", told)
        self.assertIn("2 names would print in full, and 2 plants would need a new label.", told)
        self.assertIn("2 names are still too long, and keep their name for labels.", told)
        self.assertIn("Nothing was changed. Run it again with --save", told)

    def test_with_save_names_that_fit_print_in_full_on_a_new_label(self):
        told = self.run_command("--save")
        self.assertIn("2 names now print in full, and 2 plants need a new label.", told)
        self.assertEqual(self.found(), {
            self.fits.pk: ("", None),                                   # the whole name, on a new label
            self.second.pk: ("", None),                                 # had no label yet
            self.gone.pk: ("", self.made),                              # a dead plant gets no new label
            self.exactly.pk: ("", None),                                # 36 fits
            self.long.pk: ("T. xerographica 'Silver Queen'", self.made),
            self.doubted.pk: ("P. moranensis 'Huahuapan'", self.made),  # with (cf.) after it, it does not fit
            self.plain.pk: ("", self.made),                             # had no name for labels: nothing to do
        })
        for plant in (self.fits, self.exactly):
            plant.refresh_from_db()
            self.assertEqual(plant.label_name, plant.accession.taxon.full_name)
            self.assertFalse(plant.label_name_too_long)
        # A second run finds nothing left to do.
        self.assertIn("No name with a name for labels fits in full.", self.run_command("--save"))

    def test_it_goes_by_the_number_set_on_this_server(self):
        with override_settings(LABEL_NAME_LENGTH=32):
            told = self.run_command("--save")
        self.assertIn("32 characters of a name fit on a label.", told)
        self.assertIn("Nothing to change.", told)
        self.assertEqual(self.found()[self.fits.pk], ("P. laueana 'Crimson Flame'", self.made))


class SpreadsheetStatusMigrationTests(TransactionTestCase):
    def test_statuses_taken_from_a_spreadsheet_before_this_are_taken_back(self):
        from django.db import connection
        from django.db.migrations.executor import MigrationExecutor

        before, after = [("collection", "0017_greenhouse_kind")], [("collection", "0018_conservation_claimed")]
        executor = MigrationExecutor(connection)
        executor.migrate(before)
        old = executor.loader.project_state(before).apps.get_model("collection", "Taxon")
        today = timezone.localdate()
        # As the import left them: both parts in the one box, and nothing else.
        old.objects.create(full_name="Aloe polyphylla", conservation_status="Endangered (IUCN Red List)", conservation_checked=today)
        old.objects.create(full_name="Berberis nevinii", conservation_status="Endangered (US ESA)", conservation_checked=today)
        # A lookup, and a status set by hand: both left exactly as they are.
        old.objects.create(
            full_name="Begonia ferox", conservation_status="Endangered", conservation_authority="Red List of Chinese Plants",
            conservation_note="A 2023 paper cites it.", conservation_checked=today,
        )
        old.objects.create(full_name="Rare thing", conservation_status="Rare (in the wild)", conservation_note="Set by hand.", conservation_checked=today)
        try:
            MigrationExecutor(connection).migrate(after)
            self.assertEqual(
                {t.full_name: (t.conservation_status, t.conservation_authority, t.conservation_claimed, t.conservation_checked) for t in Taxon.objects.all()},
                {
                    "Aloe polyphylla": ("", "", "Endangered (IUCN Red List)", None),
                    "Berberis nevinii": ("", "", "Endangered (US Endangered Species Act)", None),
                    "Begonia ferox": ("Endangered", "Red List of Chinese Plants", "", today),
                    "Rare thing": ("Rare (in the wild)", "", "", today),
                },
            )
        finally:
            MigrationExecutor(connection).migrate(MigrationExecutor(connection).loader.graph.leaf_nodes())


class MergeTests(TestCase):
    """Records that turned out to be one are merged from their list in Edit records."""

    @classmethod
    def setUpTestData(cls):
        cls.boss = User.objects.create_superuser("boss", password="x")
        cls.andys = Source.objects.create(name="Andy's Orchids", kind="nursery")
        cls.typo = Source.objects.create(name="Andy' Orchids", notes="Encinitas.")
        cls.orchid = Taxon.objects.create(full_name="Dracula vampira", botanical_name="Dracula vampira")
        cls.fern = Taxon.objects.create(full_name="Platycerium ridleyi", botanical_name="Platycerium ridleyi")
        cls.first = Accession.objects.create(year=2025, taxon=cls.orchid, source=cls.andys, notes="Mounted.")
        cls.second = Accession.objects.create(
            year=2026, taxon=cls.orchid, source=cls.typo, date_acquired=date(2025, 3, 9),
            received_as="plant", notes="Bought at the spring sale.", extra={"Pot": "4 in"},
        )
        cls.other = Accession.objects.create(year=2026, taxon=cls.fern, source=cls.typo)
        cls.a, cls.b = (Plant.objects.create(accession=cls.first) for _ in range(2))
        cls.c, cls.d = (Plant.objects.create(accession=cls.second) for _ in range(2))
        Plant.objects.update(label_exported_on=moment(2026, 1, 5))

    def setUp(self):
        self.client.force_login(self.boss)

    def ask(self, model, records, **more):
        chosen = {"action": "merge", "_selected_action": [str(record.pk) for record in records]}
        return self.client.post(reverse(f"admin:collection_{model}_changelist"), {**chosen, **more}, follow=True)

    # Sources

    def test_merging_sources_asks_which_to_keep_and_changes_nothing_yet(self):
        page = self.ask("source", [self.andys, self.typo])
        self.assertContains(page, "Which one is to be kept?")
        self.assertEqual(page.context["offered"], self.typo)  # the one most accessions have
        self.assertContains(page, "This cannot be undone.")
        self.assertEqual(Source.objects.count(), 2)

    def test_merged_sources_become_one_and_nothing_recorded_is_lost(self):
        page = self.ask("source", [self.andys, self.typo], keep=str(self.andys.pk))
        self.assertContains(page, "Andy&#x27; Orchids merged into Andy&#x27;s Orchids: 2 accessions changed source.")
        self.assertEqual(list(Source.objects.all()), [self.andys])
        self.assertEqual(set(self.andys.accessions.all()), {self.first, self.second, self.other})
        self.andys.refresh_from_db()
        self.assertEqual((self.andys.kind, self.andys.notes), ("nursery", "Encinitas."))

    def test_one_alone_is_not_merged(self):
        page = self.ask("source", [self.typo], keep=str(self.typo.pk))
        self.assertContains(page, "Tick two or more to merge them.")
        self.assertEqual(Source.objects.count(), 2)

    def test_merging_takes_the_right_to_delete(self):
        # A worker changes records and never deletes them, so is not offered merging.
        worker = user_with("worker", "view_source", "change_source", "view_accession", "change_accession")
        self.client.force_login(worker)
        self.assertNotContains(self.client.get(reverse("admin:collection_source_changelist")), "Merge selected")
        self.ask("source", [self.andys, self.typo], keep=str(self.andys.pk))
        self.assertEqual(Source.objects.count(), 2)
        self.client.force_login(self.boss)
        self.assertContains(self.client.get(reverse("admin:collection_source_changelist")), "Merge selected sources")

    # Accessions

    def test_merging_accessions_shows_them_side_by_side(self):
        page = self.ask("accession", [self.first, self.second])
        self.assertContains(page, "Which one is to be kept?")
        for shown in (self.a.number, self.d.number, "March 9, 2025", "need new labels"):
            self.assertContains(page, shown)
        self.assertEqual(Accession.objects.count(), 3)

    def test_merged_plants_take_the_kept_number_with_the_next_letters(self):
        kept, gone = self.first.number, self.second.number
        was = {plant: plant.number for plant in (self.a, self.b, self.c, self.d)}
        page = self.ask("accession", [self.first, self.second], keep=str(self.first.pk))
        self.assertFalse(Accession.objects.filter(pk=self.second.pk).exists())
        for plant in was:
            plant.refresh_from_db()
        # The plants of the one kept are untouched, labels and all.
        self.assertEqual([self.a.number, self.b.number], [was[self.a], was[self.b]])
        self.assertEqual(self.a.label_exported_on, moment(2026, 1, 5))
        # The others follow on, need new labels, and are still found by their old numbers.
        self.assertEqual([self.c.number, self.d.number], [f"{kept}/C", f"{kept}/D"])
        self.assertEqual({self.c.accession, self.d.accession}, {self.first})
        self.assertIsNone(self.c.label_exported_on)
        self.assertEqual(self.c.former_numbers, was[self.c])
        line = self.c.events.get(kind="renumbered")
        self.assertEqual(line.note, f"Was {was[self.c]}. Accession {gone} was merged into {kept}.")
        self.assertEqual(line.user, self.boss)
        self.assertContains(page, f"{gone} merged into {kept}.")
        self.assertContains(page, f"{was[self.d]} is now {kept}/D")
        found = self.client.get(reverse("plant_list"), {"q": was[self.c]})
        self.assertContains(found, f"{kept}/C")

    def test_blanks_in_the_one_kept_are_filled_and_its_number_stays(self):
        with override_settings(NUMBERS_MAY_CHANGE=True):  # even while a date in another year renumbers
            self.ask("accession", [self.first, self.second], keep=str(self.first.pk))
        kept = Accession.objects.get(pk=self.first.pk)
        self.assertEqual(kept.number, self.first.number)
        self.assertEqual((kept.date_acquired, kept.received_as), (date(2025, 3, 9), "plant"))
        self.assertEqual(kept.source, self.andys)  # it had one of its own
        self.assertEqual(kept.notes, "Mounted.\nBought at the spring sale.")
        self.assertEqual(kept.extra, {"Pot": "4 in"})

    def test_no_record_of_the_date_carries_over_when_no_date_does(self):
        Accession.objects.filter(pk=self.second.pk).update(date_acquired=None, date_unknown=True)
        self.ask("accession", [self.first, self.second], keep=str(self.first.pk))
        kept = Accession.objects.get(pk=self.first.pk)
        self.assertEqual((kept.date_acquired, kept.date_unknown), (None, True))

    def test_the_number_given_up_is_not_given_out_again(self):
        gone = (self.second.year, self.second.serial)
        Accession.objects.filter(pk=self.other.pk).delete()  # so that the merged one was the year's last
        self.ask("accession", [self.first, self.second], keep=str(self.first.pk))
        new = Accession.objects.create(year=gone[0], taxon=self.fern)
        self.assertGreater(new.serial, gone[1])

    def test_accessions_with_different_names_are_not_merged(self):
        page = self.ask("accession", [self.second, self.other], keep=str(self.second.pk))
        self.assertContains(page, "These accessions have different names (Dracula vampira; Platycerium ridleyi)")
        self.assertEqual(Accession.objects.count(), 3)


class DeletePlantTests(TestCase):
    """A plant that should never have been entered is deleted from its Edit page."""

    @classmethod
    def setUpTestData(cls):
        cls.manager = user_with("manager", "delete_plant", "delete_accession", "change_plant")
        cls.worker = user_with("worker", "add_plant", "change_plant")
        cls.taxon = Taxon.objects.create(full_name="Inga vera", botanical_name="Inga vera")
        source = Source.objects.create(name="Trade Winds Fruit")
        cls.kept, cls.twin = (
            Plant.objects.create(accession=Accession.objects.create(year=2022, taxon=cls.taxon, source=source, date_acquired=date(2022, 6, 6)))
            for _ in range(2)
        )

    def setUp(self):
        self.client.force_login(self.manager)
        self.url = reverse("delete_plant", args=[self.twin.pk])

    def test_it_asks_first_and_says_what_goes_and_what_stays(self):
        self.twin.events.create(date=timezone.localdate(), kind="note", note="Seen.")
        Plant.objects.filter(pk=self.twin.pk).update(notes="By the door.", label_exported_on=moment(2026, 1, 5))
        self.assertNotContains(self.client.get(reverse("edit_plant", args=[self.twin.pk])), self.url)
        self.assertContains(self.client.get(reverse("remove_plant", args=[self.twin.pk])), self.url)
        page = self.client.get(self.url)
        for said in (f"Delete {self.twin.number}?", "This cannot be undone.", "1 line of its history", "its notes: By the door.",
                     f'<a href="{reverse("remove_plant", args=[self.twin.pk])}">Remove or merge</a>',
                     f"accession {self.twin.accession.number}, which has no other plant", "Throw that label away",
                     f'<a href="{self.kept.get_absolute_url()}">{self.kept.number}</a>'):
            self.assertContains(page, said)
        self.assertNotContains(page, "0 photos")
        self.assertEqual(Plant.objects.count(), 2)  # asking deletes nothing

    def test_deleting_takes_the_accession_only_when_it_is_left_empty(self):
        accession = self.twin.accession
        second = Plant.objects.create(accession=accession)
        page = self.client.post(reverse("delete_plant", args=[second.pk]), follow=True)
        self.assertContains(page, f"Deleted {second.number}, Inga vera.")
        self.assertTrue(Accession.objects.filter(pk=accession.pk).exists())
        self.client.post(self.url)
        self.assertEqual(list(Plant.objects.all()), [self.kept])
        self.assertEqual(list(Accession.objects.all()), [self.kept.accession])
        # It is on record who deleted what.
        from django.contrib.admin.models import LogEntry
        self.assertEqual({(line.object_repr, line.user) for line in LogEntry.objects.all()},
                         {(second.number, self.manager), (self.twin.number, self.manager)})

    def test_only_a_manager_may(self):
        self.client.force_login(self.worker)
        self.assertNotContains(self.client.get(reverse("remove_plant", args=[self.twin.pk])), self.url)
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertEqual(self.client.post(self.url).status_code, 403)
        self.assertEqual(Plant.objects.count(), 2)


class RemoveOrMergeTests(TestCase):
    """Remove or merge, on a plant's page: the one place to go for a plant that should no
    longer be among the living plants, because it left, is a second record or was a mistake."""

    @classmethod
    def setUpTestData(cls):
        cls.boss = User.objects.create_superuser("boss", password="x")
        cls.worker = user_with("worker", "add_plant", "change_plant")
        cls.orchid = Taxon.objects.create(full_name="Zootrophion dayanum", botanical_name="Zootrophion dayanum")
        cls.fern = Taxon.objects.create(full_name="Platycerium ridleyi", botanical_name="Platycerium ridleyi")
        # One orchid on the books twice, with no date or old number in common.
        cls.mine = Plant.objects.create(
            accession=Accession.objects.create(year=2023, taxon=cls.orchid, date_acquired=date(2023, 2, 8)),
        )
        cls.again = Plant.objects.create(accession=Accession.objects.create(year=2026, taxon=cls.orchid), todo="Remount")
        cls.lone = Plant.objects.create(accession=Accession.objects.create(year=2018, taxon=cls.fern))

    def setUp(self):
        self.client.force_login(self.boss)
        self.url = reverse("remove_plant", args=[self.mine.pk])

    def test_a_plants_page_leads_there_for_anyone_who_may_edit(self):
        link = f'<a href="{self.url}">Remove or merge</a>'
        self.assertContains(self.client.get(reverse("edit_plant", args=[self.mine.pk])), link)
        page = self.client.get(self.url)
        for said in (f"Remove or merge {self.mine.number}", "It has left the collection", "Dead: it died",
                     "Donated: it was given away", "Removed: it was thrown out, or left some other way",
                     "It is a second record of a plant", "It should never have been entered"):
            self.assertContains(page, said)
        self.assertNotContains(page, "are for a Manager")
        # A Worker records that a plant has left, and neither merges nor deletes.
        self.client.force_login(self.worker)
        self.assertContains(self.client.get(reverse("edit_plant", args=[self.mine.pk])), link)
        page = self.client.get(self.url)
        self.assertContains(page, "It has left the collection")
        self.assertContains(page, "are for a Manager")
        for hidden in ("It is a second record", "It should never have been entered", reverse("one_plant"),
                       reverse("delete_plant", args=[self.mine.pk])):
            self.assertNotContains(page, hidden)
        self.client.logout()
        self.assertEqual(self.client.get(self.url).status_code, 302)
        self.client.force_login(user_with("looker"))
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertEqual(self.client.post(self.url, {"status": "dead"}).status_code, 403)
        self.assertEqual(Plant.objects.get(pk=self.mine.pk).status, "alive")

    def test_a_plant_that_left_keeps_its_record_and_its_history_says_why(self):
        self.client.force_login(self.worker)
        done = self.client.post(self.url, {"status": "donated", "note": "  Given to the  botany club. "}, follow=True)
        self.assertRedirects(done, reverse("edit_plant", args=[self.mine.pk]))
        self.assertContains(done, f"{self.mine.number} is recorded as donated, and is off the lists. Its record is kept.")
        plant = Plant.objects.get(pk=self.mine.pk)
        line = plant.events.get()
        self.assertEqual((plant.status, line.kind, line.user, line.date), ("donated", "note", self.worker, timezone.localdate()))
        self.assertEqual(line.note, "Status changed from alive to donated. Given to the botany club.")
        # Off the list, and found again by asking for the plants that were donated.
        self.assertNotContains(self.client.get(reverse("plant_list")), self.mine.number)
        self.assertContains(self.client.get(reverse("plant_list"), {"status": "donated"}), self.mine.number)

    def test_a_death_is_a_death_in_the_history_and_a_reason_need_not_be_given(self):
        self.client.post(self.url, {"status": "dead"})
        line = Plant.objects.get(pk=self.mine.pk).events.get()
        self.assertEqual((line.kind, line.note), ("died", "Status changed from alive to dead."))
        # A plant on the books that was never found can be recorded as gone too.
        Plant.objects.filter(pk=self.lone.pk).update(status="unknown")
        self.client.post(reverse("remove_plant", args=[self.lone.pk]), {"status": "removed", "note": "Not found in 2026."})
        lone = Plant.objects.get(pk=self.lone.pk)
        self.assertEqual((lone.status, lone.events.get().note), ("removed", "Status changed from unknown to removed. Not found in 2026."))

    def test_nothing_is_recorded_until_it_is_said_what_happened(self):
        for asked in ({}, {"note": "Gone."}, {"status": "alive"}, {"status": "unknown"}):
            page = self.client.post(self.url, asked)
            self.assertEqual(page.status_code, 200, asked)
            self.assertFalse(page.context["form"].is_valid(), asked)
        self.assertContains(self.client.post(self.url, {"note": "Gone."}), "Choose what happened to the plant.")
        plant = Plant.objects.get(pk=self.mine.pk)
        self.assertEqual((plant.status, plant.events.count()), ("alive", 0))

    def test_a_plant_that_has_left_already_is_sent_to_its_status(self):
        Plant.objects.filter(pk=self.mine.pk).update(status="donated")
        page = self.client.get(self.url)
        self.assertContains(page, "is recorded as <strong>Donated</strong>, and is off the lists.")
        self.assertNotContains(page, "Dead: it died")
        self.client.post(self.url, {"status": "dead"})
        plant = Plant.objects.get(pk=self.mine.pk)
        self.assertEqual((plant.status, plant.events.count()), ("donated", 0))
        # It can still be a second record, or a mistake.
        self.assertContains(page, "It is a second record of a plant")
        self.assertContains(page, reverse("delete_plant", args=[self.mine.pk]))

    def test_the_statuses_offered_are_those_of_a_plant_that_has_left(self):
        from . import choices
        from .forms import RemoveForm
        offered = [status for status, _ in RemoveForm.LEFT]
        self.assertEqual(offered, [status for status, _ in choices.STATUSES if status not in ("alive", "unknown")])
        self.assertFalse(set(offered) & set(choices.IN_COLLECTION))

    def test_two_records_of_one_plant_are_merged_from_the_page_of_either(self):
        # Spring cleaning does not list them: no date acquired or old number in common.
        self.assertEqual(spring_cleaning.recorded_twice(), [])
        self.assertContains(self.client.get(reverse("spring_cleaning")), "<em>Remove or merge</em>")
        asked = f'{reverse("one_plant")}?plant={self.mine.pk}&amp;plant={self.again.pk}&amp;from={self.mine.pk}'
        page = self.client.get(self.url)
        self.assertContains(page, f'<a href="{asked}"')
        self.assertContains(page, f"The same plant as {self.mine.number}")
        self.assertNotContains(page, self.lone.number)  # another name
        # The page that asks which to keep goes back to the plant, and not to Spring cleaning.
        asked = {"plant": [self.mine.pk, self.again.pk], "from": self.mine.pk}
        page = self.client.get(reverse("one_plant"), asked)
        self.assertContains(page, f'<a href="{self.url}">← {self.mine.number}</a>')
        self.assertContains(page, f'<a href="{self.url}" style="padding:10px 8px">Cancel</a>')
        self.assertContains(page, f'<input type="hidden" name="from" value="{self.mine.pk}">')
        self.assertNotContains(page, "arrived together")
        self.assertEqual(Plant.objects.count(), 3)
        # Keeping the other record: the one this was started from is the one removed.
        was = self.mine.number
        done = self.client.post(reverse("one_plant"), {**asked, "keep": self.again.pk}, follow=True)
        self.assertRedirects(done, reverse("edit_plant", args=[self.again.pk]), target_status_code=200, fetch_redirect_response=False)
        self.assertContains(done, f"{was} was folded into {self.again.number}, which is kept.")
        kept = Plant.objects.get(pk=self.again.pk)
        self.assertFalse(Plant.objects.filter(pk=self.mine.pk).exists())
        self.assertEqual((kept.todo, kept.former_numbers, kept.accession.date_acquired), ("Remount", was, date(2023, 2, 8)))

    def test_the_job_to_do_of_the_record_removed_is_kept(self):
        self.client.post(reverse("one_plant"), {"plant": [self.mine.pk, self.again.pk], "from": self.again.pk, "keep": self.mine.pk})
        self.assertEqual(Plant.objects.get(pk=self.mine.pk).todo, "Remount")
        self.assertContains(self.client.get(reverse("todo_list")), "Remount")

    def test_a_plant_alone_of_its_name_has_no_other_record_to_be(self):
        page = self.client.get(reverse("remove_plant", args=[self.lone.pk]))
        self.assertContains(page, "No other plant is called Platycerium ridleyi.")
        self.assertNotContains(page, reverse("one_plant"))

    def test_keeping_one_record_from_spring_cleaning_still_returns_there(self):
        page = self.client.get(reverse("one_plant"), {"plant": [self.mine.pk, self.again.pk]})
        self.assertContains(page, f'<a href="{reverse("spring_cleaning")}">← Spring cleaning</a>')
        self.assertContains(page, "arrived together")
        # Nor does an address that names a plant which is not one of the two.
        page = self.client.get(reverse("one_plant"), {"plant": [self.mine.pk, self.again.pk], "from": self.lone.pk})
        self.assertContains(page, "← Spring cleaning")
        done = self.client.post(reverse("one_plant"), {"plant": [self.mine.pk, self.again.pk], "keep": self.mine.pk})
        self.assertRedirects(done, reverse("spring_cleaning"))


class MoveToAnotherAccessionTests(TestCase):
    """Plants entered as one accession that did not arrive together are moved, from a
    plant's page, to the accession they belong to or to a new one."""

    @classmethod
    def setUpTestData(cls):
        cls.boss = User.objects.create_superuser("boss", password="x")
        cls.nursery = Source.objects.create(name="Plant Delights", kind="nursery")
        cls.konjac = Taxon.objects.create(full_name="Amorphophallus konjac", botanical_name="Amorphophallus konjac")
        cls.fern = Taxon.objects.create(full_name="Platycerium ridleyi", botanical_name="Platycerium ridleyi")
        cls.lump = Accession.objects.create(
            year=2020, taxon=cls.konjac, id_qualifier="cf.", source=cls.nursery, date_acquired=date(2020, 5, 2),
            received_as="plant", parentage="seed parent unknown", description="Smells of carrion.",
            notes="Corms, in one box.", extra={"Pot": "2 gal"}, card_printed="printed",
        )
        cls.a, cls.b, cls.c, cls.d = (Plant.objects.create(accession=cls.lump) for _ in range(4))
        cls.other = Accession.objects.create(year=2018, taxon=cls.konjac, date_acquired=date(2018, 9, 30))
        cls.e = Plant.objects.create(accession=cls.other)
        cls.fern_accession = Accession.objects.create(year=2020, taxon=cls.fern)
        cls.f = Plant.objects.create(accession=cls.fern_accession)
        Plant.objects.update(label_exported_on=moment(2026, 1, 5))
        Plant.objects.filter(pk=cls.b.pk).update(legacy_number="921", status="dead")

    def setUp(self):
        self.client.force_login(self.boss)

    def move(self, plant, to, *others):
        chosen = {"to": to if to == "new" else str(to.pk), "others": [str(other.pk) for other in others]}
        return self.client.post(reverse("move_plant", args=[plant.pk]), chosen, follow=True)

    def test_the_page_offers_the_accessions_of_the_name_and_a_new_one(self):
        address = reverse("move_plant", args=[self.c.pk])
        self.assertContains(self.client.get(self.c.get_absolute_url(), follow=True), f'href="{address}">Move to another accession')
        page = self.client.get(address)
        self.assertEqual(page.context["form"].fields["to"].choices, [
            ("", "Choose…"),
            ("new", f"A new accession, copied from {self.lump.number}"),
            (str(self.other.pk), f"{self.other.number} · acquired Sept. 30, 2018 · 1 plant"),
        ])
        self.assertContains(page, f"{self.b.number} · old number 921 · dead")  # offered to go too
        self.assertNotContains(page, self.fern_accession.number)
        self.assertContains(page, "which has 4 plants")
        # In number order, however many there are.
        for serial in (7, 3):
            Accession.objects.create(year=2019, serial=serial, taxon=self.konjac)
        offered = self.client.get(address).context["form"].fields["to"].choices[2:]
        self.assertEqual([label.split(" ")[0] for _, label in offered], ["2018-1", "2019-3", "2019-7"])

    def test_a_moved_plant_takes_the_number_of_the_accession_it_joins(self):
        was = self.c.number
        page = self.move(self.c, self.other)
        self.assertEqual(page.redirect_chain[0][0], self.c.get_absolute_url())
        self.c.refresh_from_db()
        self.assertEqual((self.c.accession, self.c.number), (self.other, f"{self.other.number}/B"))
        self.assertContains(page, f"{was} is now {self.c.number}, in accession {self.other.number}. It needs a new label.")
        # As for any change of number: the old one finds it, and it needs a new label.
        self.assertEqual(self.c.former_numbers, was)
        self.assertIsNone(self.c.label_exported_on)
        found = self.client.get(reverse("plant_list"), {"q": was}).context["page"].object_list
        self.assertEqual(list(found), [self.c])
        line = self.c.events.get()
        self.assertEqual((line.kind, line.user), ("renumbered", self.boss))
        self.assertEqual(line.note, f"Was {was}. Moved from accession {self.lump.number} to {self.other.number}.")
        # The plants it leaves, and the one it joins, are untouched, labels and all.
        for plant, number in ((self.a, f"{self.lump.number}/A"), (self.d, f"{self.lump.number}/D"), (self.e, f"{self.other.number}/A")):
            plant.refresh_from_db()
            self.assertEqual((plant.number, plant.label_exported_on), (number, moment(2026, 1, 5)))
        # Nor is either accession: what each says about its arrival stays.
        self.other.refresh_from_db()
        self.assertEqual((self.other.date_acquired, self.other.source, self.other.notes), (date(2018, 9, 30), None, ""))

    def test_several_go_together_to_a_new_accession_that_starts_as_a_copy(self):
        page = self.move(self.b, "new", self.c)
        new = Accession.objects.exclude(pk__in=[self.lump.pk, self.other.pk, self.fern_accession.pk]).get()
        # The next free number of the same year, and everything the old one says.
        self.assertEqual((new.year, new.serial, new.prefix), (2020, self.fern_accession.serial + 1, self.lump.prefix))
        for name in ("taxon", "id_qualifier", "source", "date_acquired", "received_as", "parentage", "description", "notes", "extra"):
            self.assertEqual(getattr(new, name), getattr(self.lump, name), name)
        self.assertEqual(new.card_printed, "")  # its card has not been printed
        self.b.refresh_from_db(), self.c.refresh_from_db()
        self.assertEqual([self.b.number, self.c.number], [f"{new.number}/A", f"{new.number}/B"])
        self.assertEqual(list(self.lump.plants.all()), [self.a, self.d])
        self.assertContains(page, f"2 plants are now in the new accession {new.number}: {new.number}/A, {new.number}/B. They need new labels.")
        self.assertContains(page, f"{new.number} starts as a copy of {self.lump.number}.")
        self.assertTrue(self.c.events.get().note.endswith(f"to {new.number}, a new accession."))
        # The new one can be chosen for a plant that was forgotten.
        self.move(self.d, new)
        self.d.refresh_from_db()
        self.assertEqual(self.d.number, f"{new.number}/C")

    def test_a_move_is_undone_by_moving_the_plant_back(self):
        was = self.c.number
        self.move(self.c, self.other)
        self.move(Plant.objects.get(pk=self.c.pk), self.lump)
        self.c.refresh_from_db()
        self.assertEqual((self.c.number, self.c.former_numbers), (was, f"{self.other.number}/B"))
        self.assertEqual(self.c.events.filter(kind="renumbered").count(), 2)

    def test_the_letters_a_plant_took_with_it_are_not_given_to_another(self):
        self.move(self.d, self.other)  # the last of its accession: /D
        late = Plant.objects.create(accession=self.lump)
        self.assertEqual(late.number, f"{self.lump.number}/E")  # the pot of /D may still carry its label
        self.move(Plant.objects.get(pk=self.d.pk), self.lump)
        self.d.refresh_from_db()
        self.assertEqual(self.d.number, f"{self.lump.number}/D")
        # And the letters it had in the other accession stay its own there too.
        self.assertEqual(Plant.objects.create(accession=self.other).number, f"{self.other.number}/C")

    def test_a_plant_keeps_the_letters_of_its_subcollection(self):
        glass = Subcollection.objects.create(name="Glasshouse", prefix="GH")
        self.c.transfer(glass)
        self.move(Plant.objects.get(pk=self.c.pk), self.other)
        self.c.refresh_from_db()
        self.assertEqual((self.c.number, self.c.subcollection), (f"GH{self.other.bare_number}/B", glass))

    def test_a_new_accession_for_every_plant_is_refused(self):
        page = self.move(self.a, "new", self.b, self.c, self.d)
        self.assertContains(page, "would only give them new numbers")
        self.assertEqual(Accession.objects.count(), 3)
        self.assertEqual(self.lump.plants.count(), 4)
        # A plant alone in its accession is not offered one.
        choices = self.client.get(reverse("move_plant", args=[self.e.pk])).context["form"].fields["to"].choices
        self.assertEqual([value for value, _ in choices], ["", str(self.lump.pk)])
        self.move(self.e, "new")
        self.assertEqual(Accession.objects.count(), 3)

    def test_an_accession_left_with_no_plants_is_kept(self):
        was = self.e.number
        page = self.move(self.e, self.lump)
        self.assertContains(page, f"Accession {self.other.number} has no plants left. It is kept as it is")
        kept = Accession.objects.get(pk=self.other.pk)
        self.assertEqual((kept.plants.count(), kept.date_acquired), (0, date(2018, 9, 30)))
        self.e.refresh_from_db()
        self.assertEqual((self.e.number, self.e.former_numbers), (f"{self.lump.number}/E", was))
        # Its number is not given out again, even when it has been removed by hand.
        kept.delete()
        self.assertGreater(Accession.objects.create(year=2018, taxon=self.fern).serial, self.other.serial)

    def test_only_accessions_of_the_same_name_are_moved_between(self):
        from .merging import move_plants
        self.move(self.c, self.fern_accession)  # not among the choices
        with self.assertRaises(ValueError):
            move_plants([self.c], to=self.fern_accession)
        with self.assertRaises(ValueError):
            move_plants([self.c, self.e], to=None)  # nor from two accessions at once
        self.c.refresh_from_db()
        self.assertEqual((self.c.accession, self.c.events.count()), (self.lump, 0))

    def test_a_plant_with_nowhere_to_go_is_not_offered_a_move(self):
        address = reverse("move_plant", args=[self.f.pk])
        self.assertNotContains(self.client.get(self.f.get_absolute_url(), follow=True), address)
        page = self.client.get(address, follow=True)
        self.assertEqual(page.redirect_chain[0][0], self.f.get_absolute_url())
        self.assertContains(page, "no other accession to move it to")

    def test_moving_is_for_those_who_may_merge(self):
        # A worker changes plants and accessions and never deletes; this corrects the
        # records as merging does, and takes the same rights.
        worker = user_with("worker", "view_plant", "change_plant", "add_plant", "change_accession", "add_accession")
        self.client.force_login(worker)
        address = reverse("move_plant", args=[self.c.pk])
        self.assertNotContains(self.client.get(self.c.get_absolute_url(), follow=True), address)
        self.assertEqual(self.client.get(address).status_code, 403)
        self.assertEqual(self.client.post(address, {"to": str(self.other.pk)}).status_code, 403)
        self.c.refresh_from_db()
        self.assertEqual(self.c.accession, self.lump)

    def test_moving_is_allowed_while_numbers_are_otherwise_locked(self):
        with override_settings(NUMBERS_MAY_CHANGE=False):
            self.move(self.c, self.other)
        self.c.refresh_from_db()
        self.assertEqual(self.c.accession, self.other)


class SourcePageTests(TestCase):
    """A source's page in Edit records lists what came from it."""

    @classmethod
    def setUpTestData(cls):
        cls.boss = User.objects.create_superuser("boss", password="x")
        cls.andys = Source.objects.create(name="Andy's Orchids")
        cls.elsewhere = Source.objects.create(name="Elsewhere")
        orchid = Taxon.objects.create(full_name="Dracula vampira", botanical_name="Dracula vampira")
        fern = Taxon.objects.create(full_name="Platycerium ridleyi", botanical_name="Platycerium ridleyi")
        cls.first = Accession.objects.create(year=2025, taxon=orchid, source=cls.andys, date_acquired=date(2025, 3, 9))
        cls.second = Accession.objects.create(year=2026, taxon=fern, source=cls.andys, date_unknown=True)
        cls.other = Accession.objects.create(year=2026, taxon=fern, source=cls.elsewhere)
        cls.alive = Plant.objects.create(accession=cls.first)
        cls.dead = Plant.objects.create(accession=cls.first, status="dead")
        cls.theirs = Plant.objects.create(accession=cls.other)

    def setUp(self):
        self.client.force_login(self.boss)

    def page(self, source):
        return self.client.get(reverse("admin:collection_source_change", args=[source.pk]))

    def test_it_lists_its_accessions_and_their_plants(self):
        page = self.page(self.andys)
        for accession in (self.first, self.second):
            address = reverse("admin:collection_accession_change", args=[accession.pk])
            self.assertContains(page, f'<a href="{address}">{accession.number}</a>', html=True)
        self.assertContains(page, "Dracula vampira")
        self.assertContains(page, "9 Mar 2025")
        self.assertContains(page, "no record of the date")
        self.assertContains(page, f'<a href="{self.alive.get_absolute_url()}">{self.alive.number}</a>', html=True)
        # A plant that is gone is still listed, and says so.
        self.assertContains(page, f"{self.dead.number}</a> (dead)")
        # Nothing from anywhere else.
        self.assertNotContains(page, self.other.number)

    def test_a_source_nothing_came_from_says_so_and_a_new_one_says_nothing(self):
        empty = Source.objects.create(name="Nobody yet")
        self.assertContains(self.page(empty), "None yet.")
        self.assertNotContains(self.client.get(reverse("admin:collection_source_add")), "Accessions:")
        self.assertContains(self.page(empty), "Accessions:")


class DescriptionCardTests(TestCase):
    """A description is printed on a card that stands beside the plants of its accession."""

    @classmethod
    def setUpTestData(cls):
        cls.taxon = Taxon.objects.create(
            full_name="Deppea splendens", botanical_name="Deppea splendens", common_name="golden fuchsia",
            conservation_status="Extinct in the Wild", conservation_authority="IUCN Red List",
        )
        cls.accession = Accession.objects.create(
            year=2020, taxon=cls.taxon, description="Not a fuchsia: *Deppea* is in the coffee family.\n\n<Gone> from the wild.",
        )
        cls.plant = Plant.objects.create(accession=cls.accession, location=Location.objects.create(name="Bench 1"))
        cls.plain = Accession.objects.create(year=2020, taxon=cls.taxon)  # no description, so no card
        Plant.objects.create(accession=cls.plain)
        cls.lost = Accession.objects.create(year=2020, taxon=cls.taxon, description="Its plant has died.")
        Plant.objects.create(accession=cls.lost, status="dead")
        cls.editor = user_with("editor", "change_plant", "change_accession")
        cls.viewer = user_with("viewer")

    def setUp(self):
        self.client.force_login(self.editor)

    def marks(self, page):
        return {f"card-{accession.pk}": accession.card_mark for accession in page.context["due"]}

    def test_asterisks_make_italics_and_nothing_else_is_markup(self):
        self.client.logout()
        page = self.client.get(f"/p/{self.plant.pk}")
        self.assertContains(page, "<p>Not a fuchsia: <i>Deppea</i> is in the coffee family.</p>", html=True)
        self.assertContains(page, "&lt;Gone&gt; from the wild.")
        from .templatetags.descriptions import described
        self.assertEqual(described("2 * 3 * 4 and a lone * stay"), "<p>2 * 3 * 4 and a lone * stay</p>")
        self.assertEqual(described("*Vitis vinifera* and *S. unilobum*"), "<p><i>Vitis vinifera</i> and <i>S. unilobum</i></p>")

    def test_a_card_is_due_until_it_is_marked_as_printed(self):
        page = self.client.get(reverse("cards"))
        self.assertContains(page, "1 of 1 card to print")
        self.assertEqual(page.context["due"], [self.accession])  # not the one without words, nor the dead one
        self.assertContains(page, "Bench 1")

        printed = self.client.get(reverse("cards_print"))
        self.assertContains(printed, "<h1>golden fuchsia</h1>", html=True)
        self.assertContains(printed, '<p class="latin"><i>Deppea splendens</i></p>', html=True)
        self.assertContains(
            printed, '<p class="status"><span class="danger">Extinct in the Wild</span> · IUCN Red List</p>', html=True
        )
        self.assertContains(printed, "<i>Deppea</i> is in the coffee family")
        self.assertContains(printed, f'<p class="number">{self.accession.number}</p>', html=True)
        self.assertContains(printed, "@page { size: 6in 4in;")
        # Safari cuts the top off a card, and the page says which browser to use.
        self.assertContains(printed, "Print from Chrome or Firefox.")

        self.client.post(reverse("cards"), self.marks(printed))
        self.assertContains(self.client.get(reverse("cards")), "0 of 1 card to print")
        self.assertContains(self.client.get(reverse("cards_print")), "No card needs printing.")
        # Every card can still be shown, and one from its plant's page.
        self.assertContains(self.client.get(reverse("cards_print"), {"all": ""}), "golden fuchsia")
        self.assertContains(self.client.get(self.plant.get_absolute_url(), follow=True), reverse("card_print", args=[self.accession.pk]))
        self.assertContains(self.client.get(reverse("card_print", args=[self.lost.pk])), "Its plant has died.")
        self.assertEqual(self.client.get(reverse("card_print", args=[self.plain.pk])).status_code, 404)

    def test_a_card_is_due_again_when_anything_on_it_changes(self):
        def mark_printed():
            self.client.post(reverse("cards"), self.marks(self.client.get(reverse("cards_print"))))
            self.assertEqual(self.client.get(reverse("cards")).context["due"], [])

        def due():
            return self.client.get(reverse("cards")).context["due"]

        mark_printed()
        Accession.objects.filter(pk=self.accession.pk).update(description="New words.")
        self.assertEqual(due(), [self.accession])
        self.assertContains(self.client.get(reverse("cards")), '<span class="tag warn">changed</span>', html=True)
        mark_printed()
        Taxon.objects.filter(pk=self.taxon.pk).update(common_name="golden deppea")
        self.assertEqual(due(), [self.accession])
        mark_printed()
        Taxon.objects.filter(pk=self.taxon.pk).update(conservation_status="Vulnerable")
        self.assertEqual(due(), [self.accession])
        # Red for endangered and yellow for any other special status, as on the plant's page.
        self.assertContains(self.client.get(reverse("cards_print")), '<span class="watch">Vulnerable</span>', html=True)
        mark_printed()
        Accession.objects.filter(pk=self.accession.pk).update(number="LR2020-99")
        self.assertEqual(due(), [self.accession])
        mark_printed()
        # A status that is not special is not on the card, so changing it calls for no new one.
        Taxon.objects.filter(pk=self.taxon.pk).update(conservation_status="Least Concern")
        self.assertEqual(due(), [self.accession])
        mark_printed()
        Taxon.objects.filter(pk=self.taxon.pk).update(conservation_authority="Somebody else")
        self.assertEqual(due(), [])

    def test_a_card_changed_after_the_page_was_opened_stays_due(self):
        shown = self.marks(self.client.get(reverse("cards_print")))
        Accession.objects.filter(pk=self.accession.pk).update(description="Rewritten while the printer ran.")
        self.client.post(reverse("cards"), shown)
        self.assertEqual(self.client.get(reverse("cards")).context["due"], [self.accession])

    def test_a_name_without_a_common_name_heads_its_card(self):
        Taxon.objects.filter(pk=self.taxon.pk).update(common_name="")
        printed = self.client.get(reverse("cards_print"))
        self.assertContains(printed, "<h1><i>Deppea splendens</i></h1>", html=True)
        self.assertNotContains(printed, 'class="latin"')

    def test_cards_are_for_those_who_may_change_accessions(self):
        self.client.force_login(self.viewer)
        for url in (reverse("cards"), reverse("cards_print"), reverse("card_print", args=[self.accession.pk])):
            self.assertEqual(self.client.get(url).status_code, 403)
        self.assertNotContains(self.client.get(reverse("plant_list")), reverse("cards"))
        self.client.force_login(self.editor)
        self.assertContains(self.client.get(reverse("plant_list")), reverse("cards"))


class ImportDescriptionsTests(TestCase):
    """Descriptions written elsewhere are put on accessions from a file."""

    @classmethod
    def setUpTestData(cls):
        cls.vine = Taxon.objects.create(full_name="Vitis vinifera", botanical_name="Vitis vinifera", common_name="common grape vine")
        cls.arum = Taxon.objects.create(full_name="Amorphophallus titanum", botanical_name="Amorphophallus titanum", common_name="corpse flower")
        cls.table, cls.wine = (Accession.objects.create(year=2014, taxon=cls.vine) for _ in range(2))
        cls.arums = [Accession.objects.create(year=2020, taxon=cls.arum) for _ in range(3)]

    def run_file(self, rows, *flags):
        with tempfile.NamedTemporaryFile("w", suffix=".csv", newline="", encoding="utf-8", delete=False) as handle:
            import csv
            writer = csv.writer(handle)
            writer.writerow(["name", "accession", "common_name", "description"])
            writer.writerows(rows)
        self.addCleanup(os.unlink, handle.name)
        out = io.StringIO()
        call_command("import_descriptions", handle.name, *flags, stdout=out)
        return out.getvalue()

    def descriptions(self, accessions):
        return [Accession.objects.get(pk=accession.pk).description for accession in accessions]

    def test_a_name_gives_every_accession_of_it_the_words_and_an_accession_number_only_one(self):
        rows = [
            ["Amorphophallus titanum", "", "titan arum", "The *largest* of all.\r\n\r\nIt smells."],
            ["", self.wine.number, "", "Wine grapes are small."],
            ["", self.table.number, "", "Table grapes are firm."],
            ["Solandra maxima", "", "cup of gold", "Not in the collection."],
        ]
        said = self.run_file(rows)
        self.assertIn("5 accessions would be given a description.", said)
        self.assertIn("Nothing was changed.", said)
        self.assertIn("there is no accession of Solandra maxima", said)
        self.assertEqual(self.descriptions(self.arums), ["", "", ""])
        self.assertEqual(Taxon.objects.get(pk=self.arum.pk).common_name, "corpse flower")

        said = self.run_file(rows, "--save")
        self.assertIn("5 accessions given a description.", said)
        self.assertIn("Amorphophallus titanum: common name corpse flower → titan arum", said)
        self.assertEqual(self.descriptions(self.arums), ["The *largest* of all.\n\nIt smells."] * 3)
        self.assertEqual(self.descriptions([self.table, self.wine]), ["Table grapes are firm.", "Wine grapes are small."])
        self.assertEqual(Taxon.objects.get(pk=self.arum.pk).common_name, "titan arum")
        # A row for one accession never renames: its name is shared with the others.
        self.assertEqual(Taxon.objects.get(pk=self.vine.pk).common_name, "common grape vine")
        # Run again, it finds nothing left to do.
        said = self.run_file(rows, "--save")
        self.assertIn("0 accessions given a description.", said)
        self.assertIn("5 already have the same one.", said)

    def test_a_description_already_there_is_left_alone_unless_told_to_replace_it(self):
        Accession.objects.filter(pk=self.arums[0].pk).update(description="Written by hand.")
        rows = [["Amorphophallus titanum", "", "", "From the file."]]
        said = self.run_file(rows, "--save")
        self.assertIn(f"{self.arums[0].number} (Amorphophallus titanum): has another description already. Left alone.", said)
        self.assertEqual(self.descriptions(self.arums), ["Written by hand.", "From the file.", "From the file."])
        self.run_file(rows, "--save", "--replace")
        self.assertEqual(self.descriptions(self.arums), ["From the file."] * 3)

    def test_a_file_without_its_columns_is_refused(self):
        from django.core.management.base import CommandError
        with tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False) as handle:
            handle.write("plant,words\nVitis,Grapes\n")
        self.addCleanup(os.unlink, handle.name)
        with self.assertRaises(CommandError):
            call_command("import_descriptions", handle.name, stdout=io.StringIO())


class SpringCleaningTests(TestCase):
    """Utilities → Spring cleaning looks through the collection for plants recorded twice,
    names and sources spelled two ways, and records with no plants."""

    @classmethod
    def setUpTestData(cls):
        cls.boss = User.objects.create_superuser("boss", password="x")
        cls.worker = user_with("worker", "add_plant", "change_plant", "change_accession", "change_taxon")
        cls.nursery = Source.objects.create(name="Kawamoto Orchids")
        cls.bench = Location.objects.create(name="Bench 1", kind="bench")
        cls.orchid = Taxon.objects.create(full_name="Coelogyne cristata", botanical_name="Coelogyne cristata")
        cls.fern = Taxon.objects.create(full_name="Platycerium ridleyi", botanical_name="Platycerium ridleyi")
        arrived = date(2017, 5, 3)
        # One orchid, on two old lists under two old numbers.
        cls.first = Accession.objects.create(year=2017, taxon=cls.orchid, source=cls.nursery, date_acquired=arrived)
        cls.second = Accession.objects.create(year=2017, taxon=cls.orchid, source=cls.nursery, date_acquired=arrived)
        cls.a = Plant.objects.create(accession=cls.first, legacy_number="800", location=cls.bench)
        cls.b = Plant.objects.create(accession=cls.second, legacy_number="2020-198")
        # A fern nobody takes for another.
        cls.lone = Plant.objects.create(accession=Accession.objects.create(year=2018, taxon=cls.fern))
        cls.page = reverse("spring_cleaning")

    def setUp(self):
        self.client.force_login(self.boss)

    def groups(self):
        return [[plant.number for plant in group["plants"]] for group in spring_cleaning.recorded_twice()]

    def another(self, taxon=None, plants=1, **details):
        accession = Accession.objects.create(year=2019, taxon=taxon or self.fern, **details)
        return [Plant.objects.create(accession=accession) for _ in range(plants)]

    # Who it is for

    def test_it_is_on_utilities_for_those_who_may_merge_and_delete(self):
        link = f'href="{self.page}"'
        self.assertContains(self.client.get(reverse("utilities")), link)
        self.client.force_login(self.worker)
        self.assertNotContains(self.client.get(reverse("utilities")), link)
        for address in (self.page, reverse("one_plant"), reverse("delete_unused")):
            self.assertEqual(self.client.get(address).status_code, 403)
        asked = {"plant": [self.a.pk, self.b.pk], "keep": self.a.pk}
        self.assertEqual(self.client.post(reverse("one_plant"), asked).status_code, 403)
        self.assertEqual(Plant.objects.count(), 3)

    # Plants that may be recorded twice

    def test_plants_of_one_name_acquired_on_one_day_are_listed_together(self):
        self.assertEqual(self.groups(), [[self.a.number, self.b.number]])
        group = spring_cleaning.recorded_twice()[0]
        self.assertEqual((group["why"], group["date"], group["source"]), ("the same date acquired", date(2017, 5, 3), self.nursery))
        self.assertEqual(group["differs"], {"date": False, "source": False, "old": True, "place": True, "status": False})

    def test_so_are_plants_of_one_name_with_one_old_number_however_it_was_typed(self):
        one, = self.another(date_acquired=date(2019, 1, 1))
        two, = self.another()
        Plant.objects.filter(pk=one.pk).update(legacy_number="AB 12")
        Plant.objects.filter(pk=two.pk).update(legacy_number="ab-12")
        group = spring_cleaning.recorded_twice()[1]
        self.assertEqual([plant.number for plant in group["plants"]], [one.number, two.number])
        self.assertEqual(group["why"], "the same old number")
        self.assertTrue(group["differs"]["date"])
        self.assertFalse(group["differs"]["old"])

    def test_the_same_old_number_under_another_name_is_not_a_second_record(self):
        Plant.objects.filter(pk=self.lone.pk).update(legacy_number="800")
        self.assertEqual(self.groups(), [[self.a.number, self.b.number]])

    def test_plants_of_one_accession_are_not_listed_since_they_arrived_together(self):
        self.another(plants=2, date_acquired=date(2019, 1, 1))
        self.assertEqual(self.groups(), [[self.a.number, self.b.number]])

    def test_a_plant_not_yet_found_is_left_out(self):
        Plant.objects.filter(pk=self.b.pk).update(status="unknown")
        self.assertEqual(self.groups(), [])
        page = self.client.get(self.page)
        self.assertContains(page, "Left out: 1 plant not yet found (Unknown).")
        self.assertNotContains(page, self.b.number)
        # One that died is still a record that may be a second one.
        Plant.objects.filter(pk=self.b.pk).update(status="dead")
        self.assertEqual(self.groups(), [[self.a.number, self.b.number]])

    def test_a_group_says_how_many_of_its_plants_were_left_out(self):
        extra = Plant.objects.create(accession=self.second, status="unknown")
        self.assertEqual(spring_cleaning.recorded_twice()[0]["not_found"], 1)
        page = self.client.get(self.page)
        self.assertContains(page, "Not shown: 1 plant of these accessions not yet found.")
        self.assertNotContains(page, extra.number)

    def test_accessions_that_share_one_are_one_group(self):
        third, = self.another(taxon=self.orchid)
        Plant.objects.filter(pk=third.pk).update(legacy_number="800")
        self.assertEqual(self.groups(), [[self.a.number, self.b.number, third.number]])
        self.assertEqual(spring_cleaning.recorded_twice()[0]["why"], "the same date acquired and the same old number")

    def test_the_page_shows_them_side_by_side_with_both_ways_to_put_them_right(self):
        page = self.client.get(self.page)
        for said in (
            "1 group of plants that may be recorded twice", "0 pairs spelled nearly alike", "0 records with no plants",
            "<i>Coelogyne cristata</i>", "the same date acquired",
            "from Kawamoto Orchids", f'<a href="{self.a.get_absolute_url()}">{self.a.number}</a>',
            '<td class="differs">800</td>', '<td class="differs">2020-198</td>',
            f'<input type="hidden" name="plant" value="{self.b.pk}">',
            f'<input type="hidden" name="_selected_action" value="{self.second.pk}">',
            f'<input type="hidden" name="next" value="{self.page}">',
            "One plant, recorded twice: keep one record", "Separate plants that arrived together: make one accession",
        ):
            self.assertContains(page, said)
        self.assertNotContains(page, self.lone.number)
        self.assertNotContains(page, "<th>Acquired</th>")  # the same for both, so said once above the table

    # One plant, recorded twice

    def test_keeping_one_record_asks_which_and_changes_nothing_yet(self):
        asked = {"plant": [self.a.pk, self.b.pk]}
        page = self.client.get(reverse("one_plant"), asked)
        for said in ("One plant, recorded twice?", "This cannot be undone.", self.a.number, self.b.number,
                     "Keep the one whose label is on the plant.", "not made"):
            self.assertContains(page, said)
        self.assertNotContains(page, " checked>")  # neither is offered: which label is on the plant is for a person to say
        self.assertNotContains(page, "Same plant")
        again = self.client.post(reverse("one_plant"), asked)
        self.assertContains(again, "Choose the record to keep.")
        self.assertEqual(Plant.objects.count(), 3)

    def test_the_record_kept_takes_what_the_other_had(self):
        Plant.objects.filter(pk=self.a.pk).update(notes="Mounted on cork.", label_exported_on=moment(2026, 1, 5))
        Plant.objects.filter(pk=self.b.pk).update(
            notes="Flowers in March.", value=Decimal("40"), value_basis="purchase", todo="Repot",
            last_checked=date(2026, 12, 9), last_check_result="present",
        )
        line = self.b.events.create(date=date(2026, 12, 9), kind="check", result="present")
        Accession.objects.filter(pk=self.second.pk).update(received_as="division", notes="From the spring sale.")
        was, gone = self.b.number, self.second.number
        done = self.client.post(reverse("one_plant"), {"plant": [self.a.pk, self.b.pk], "keep": self.a.pk}, follow=True)
        self.assertRedirects(done, self.page)
        self.assertContains(done, f"{was} was folded into {self.a.number}, which is kept. Removed with it: accession {gone}.")
        kept = Plant.objects.get(pk=self.a.pk)
        self.assertFalse(Plant.objects.filter(pk=self.b.pk).exists())
        self.assertFalse(Accession.objects.filter(pk=self.second.pk).exists())
        self.assertEqual((kept.number, kept.legacy_number, kept.location), (self.a.number, "800", self.bench))
        self.assertEqual(kept.label_exported_on, moment(2026, 1, 5))  # its label still says its number
        self.assertEqual(kept.notes, "Mounted on cork.\nAlso carried the old number 2020-198.\nFlowers in March.")
        self.assertEqual((kept.value, kept.value_basis, kept.todo), (Decimal("40"), "purchase", "Repot"))
        self.assertEqual((kept.last_checked, kept.last_check_result), (date(2026, 12, 9), "present"))
        self.assertEqual(kept.former_numbers, was)
        self.assertEqual(Event.objects.get(pk=line.pk).plant, kept)
        self.assertEqual(
            kept.events.get(kind="note").note, f"{was} was a second record of this plant, and was folded into this one."
        )
        self.assertEqual((kept.accession.received_as, kept.accession.notes), ("division", "From the spring sale."))
        # The number that is gone still finds the plant, and is not given out again.
        self.assertContains(self.client.get(reverse("plant_list"), {"q": was, "status": "all"}), self.a.number)
        self.assertEqual(Accession.objects.create(year=2017, taxon=self.fern).serial, self.second.serial + 1)
        self.assertEqual(spring_cleaning.recorded_twice(), [])

    def test_the_record_kept_takes_the_old_number_and_place_it_lacks(self):
        Plant.objects.filter(pk=self.b.pk).update(legacy_number="")
        merging.fold_plants(Plant.objects.get(pk=self.b.pk), [self.a])
        kept = Plant.objects.get(pk=self.b.pk)
        self.assertEqual((kept.legacy_number, kept.location, kept.notes), ("800", self.bench, ""))
        self.assertFalse(Accession.objects.filter(pk=self.first.pk).exists())

    def test_the_same_old_number_typed_two_ways_is_not_written_twice(self):
        Plant.objects.filter(pk=self.b.pk).update(legacy_number="0800")
        Plant.objects.filter(pk=self.a.pk).update(legacy_number="08 00")
        merging.fold_plants(Plant.objects.get(pk=self.a.pk), [Plant.objects.get(pk=self.b.pk)])
        self.assertEqual(Plant.objects.get(pk=self.a.pk).notes, "")

    def test_photos_go_to_the_record_kept_with_their_files(self):
        from . import photos
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        settings = override_settings(MEDIA_ROOT=folder.name)
        settings.enable()
        self.addCleanup(settings.disable)
        photo = photos.add(self.b, camera_photo(size=(800, 600)))
        self.client.post(reverse("one_plant"), {"plant": [self.a.pk, self.b.pk], "keep": self.a.pk})
        photo = Photo.objects.get(pk=photo.pk)
        self.assertEqual(photo.plant, self.a)
        self.assertTrue(photo.image.storage.exists(photo.image.name))
        self.assertTrue(photo.small.storage.exists(photo.small.name))
        self.assertEqual(self.client.get(reverse("photo_file", args=[photo.pk, "small"])).status_code, 200)

    def test_with_more_than_two_only_the_ticked_are_the_same_plant(self):
        twin = Plant.objects.create(accession=self.second, legacy_number="2020-199")
        asked = {"plant": [self.a.pk, self.b.pk, twin.pk]}
        self.assertContains(self.client.get(reverse("one_plant"), asked), "Same plant")
        none = self.client.post(reverse("one_plant"), {**asked, "keep": self.a.pk})
        self.assertContains(none, "Tick the records that are the same plant as the one you keep.")
        self.assertEqual(Plant.objects.count(), 4)
        done = self.client.post(reverse("one_plant"), {**asked, "keep": self.a.pk, "same": [self.a.pk, self.b.pk]}, follow=True)
        self.assertContains(done, f"{self.b.number} was folded into {self.a.number}, which is kept.")
        self.assertNotContains(done, "Removed with it")
        # The accession keeps its other plant, and that plant's letter is not given to another.
        self.assertEqual(list(self.second.plants.all()), [twin])
        self.assertEqual(Plant.objects.create(accession=self.second).number, f"{self.second.number}/C")

    def test_records_under_different_names_are_never_folded(self):
        with self.assertRaises(ValueError):
            merging.fold_plants(self.a, [self.lone])
        gone = self.client.get(reverse("one_plant"), {"plant": [self.a.pk, self.lone.pk]}, follow=True)
        self.assertRedirects(gone, self.page)
        self.assertContains(gone, "Those records are no longer there to be compared.")
        for asked in ({"plant": [self.a.pk]}, {"plant": ["not-a-plant", self.a.pk]}, {}):
            self.assertRedirects(self.client.get(reverse("one_plant"), asked), self.page)

    def test_what_was_removed_is_listed_under_recent_actions(self):
        from django.contrib.admin.models import DELETION, LogEntry
        was = self.b.number
        self.client.post(reverse("one_plant"), {"plant": [self.a.pk, self.b.pk], "keep": self.a.pk})
        self.assertEqual(LogEntry.objects.get(action_flag=DELETION).object_repr, was)

    # Separate plants that arrived together

    def test_making_one_accession_is_the_merge_of_edit_records_and_comes_back(self):
        merge = reverse("admin:collection_accession_changelist")
        asked = {"action": "merge", "_selected_action": [str(self.first.pk), str(self.second.pk)], "next": self.page}
        page = self.client.post(merge, asked)
        self.assertContains(page, "Which one is to be kept?")
        self.assertContains(page, f'<input type="hidden" name="next" value="{self.page}">')
        self.assertContains(page, f'<a href="{self.page}" class="closelink">Cancel</a>')
        self.assertEqual(Accession.objects.count(), 3)
        done = self.client.post(merge, {**asked, "keep": str(self.first.pk)}, follow=True)
        self.assertRedirects(done, self.page)
        self.assertContains(done, f"{self.second.number} merged into {self.first.number}.")
        self.assertEqual(Plant.objects.get(pk=self.b.pk).number, f"{self.first.number}/B")
        self.assertEqual(spring_cleaning.recorded_twice(), [])

    def test_merging_only_ever_returns_to_a_page_of_this_site(self):
        merge = reverse("admin:collection_accession_changelist")
        asked = {
            "action": "merge", "_selected_action": [str(self.first.pk), str(self.second.pk)],
            "next": "https://elsewhere.example/", "keep": str(self.first.pk),
        }
        self.assertRedirects(self.client.post(merge, asked), merge)

    # Spelled nearly alike

    def test_letters_apart(self):
        for one, other, apart in (
            ("ionantha", "ionantha", 0), ("ionantha", "ionanta", 1), ("ionantha", "ionnatha", 2),
            ("cristata", "cristatum", 2), ("striata", "striatula", 2), ("alba", "rubra", 3), ("a", "abcdef", 3),
        ):
            self.assertEqual(spring_cleaning.letters_apart(one, other), apart, (one, other))

    def test_names_a_letter_or_two_apart_are_listed_as_a_pair(self):
        right = Taxon.objects.create(full_name="Tillandsia ionantha")
        wrong = Taxon.objects.create(full_name="Tilandsia ionantha")
        quoted = Taxon.objects.create(full_name="Tillandsia ionantha 'Fuego'")
        Taxon.objects.create(full_name="Tillandsia ionantha  Fuego")   # the same but for its marks and spaces
        for name in ("Aloe alba", "Aloe alta", "Hoya sp. 1", "Hoya sp. 2", "Tillandsia stricta"):
            Taxon.objects.create(full_name=name)  # short words, figures, and another species: not look-alikes
        plant, = self.another(taxon=wrong)
        self.another(taxon=wrong)
        pairs = spring_cleaning.names_alike()
        self.assertEqual(
            [(pair["one"].full_name, pair["other"].full_name) for pair in pairs],
            [("Tilandsia ionantha", "Tillandsia ionantha"), ("Tillandsia ionantha  Fuego", "Tillandsia ionantha 'Fuego'")],
        )
        # Only the misspelled one has a plant, so only it can be renamed, from that plant's Edit page.
        self.assertEqual(pairs[0]["use_one"], "")
        self.assertTrue(pairs[0]["use_other"].startswith(reverse("edit_plant", args=[plant.pk]) + "?name=Tillandsia+ionantha&scope=all"))
        page = self.client.get(self.page)
        self.assertContains(page, "Call them all Tillandsia ionantha…")
        self.assertContains(page, "The one with no plants can be deleted below.")
        self.assertNotContains(page, "Call them all Tilandsia ionantha…")
        edit = self.client.get(pairs[0]["use_other"])
        self.assertContains(edit, 'name="rename_scope" value="all" style="width:auto" checked')
        self.assertContains(edit, f'name="next" value="{self.page}"')
        self.assertEqual((right.full_name, quoted.full_name), ("Tillandsia ionantha", "Tillandsia ionantha 'Fuego'"))

    def test_sources_spelled_nearly_alike_are_merged_as_in_edit_records(self):
        typo = Source.objects.create(name="Kawamoto Orchid")
        marks = Source.objects.create(name="kawamoto-orchids")
        for name in ("Sale 2019", "Sale 2020", "UCB", "UCD"):
            Source.objects.create(name=name)
        pairs = {frozenset((pair["one"].name, pair["other"].name)) for pair in spring_cleaning.sources_alike()}
        self.assertEqual(pairs, {
            frozenset(("Kawamoto Orchids", "Kawamoto Orchid")), frozenset(("Kawamoto Orchids", "kawamoto-orchids")),
            frozenset(("Kawamoto Orchid", "kawamoto-orchids")),
        })
        page = self.client.get(self.page)
        self.assertContains(page, "One source: merge…")
        self.assertContains(page, "3 pairs spelled nearly alike")
        merge = reverse("admin:collection_source_changelist")
        asked = {"action": "merge", "_selected_action": [str(self.nursery.pk), str(typo.pk)], "next": self.page}
        self.assertContains(self.client.post(merge, asked), "Which one is to be kept?")
        self.assertRedirects(self.client.post(merge, {**asked, "keep": str(self.nursery.pk)}), self.page)
        self.assertFalse(Source.objects.filter(pk=typo.pk).exists())
        self.assertTrue(Source.objects.filter(pk=marks.pk).exists())

    # Records with no plants

    def unused(self):
        return {
            kind: [(str(row["record"]), row["ticked"], row["said"]) for row in rows]
            for kind, rows in spring_cleaning.no_plants().items()
        }

    def test_accessions_names_and_sources_that_no_plant_uses_are_listed(self):
        self.assertEqual(self.unused(), {"accessions": [], "names": [], "sources": []})
        moss = Taxon.objects.create(full_name="Tillandsia usneoides")
        cycad = Taxon.objects.create(full_name="Zamia furfuracea", care_notes="Keep dry in winter.")
        Source.objects.create(name="Plant sale", notes="Every April.")
        empty = Accession.objects.create(year=2020, taxon=moss, source=Source.objects.create(name="A neighbour"))
        noted = Accession.objects.create(year=2020, taxon=self.fern, notes="Seed, never came up.")
        Plant.objects.filter(pk=self.lone.pk).update(status="dead")  # a plant that died is still a plant
        self.assertEqual(self.unused(), {
            "accessions": [(empty.number, True, ""), (noted.number, False, "has notes")],
            "names": [
                ("Tillandsia usneoides", True, f"the name of {empty.number}, which goes first"),
                ("Zamia furfuracea", False, "has notes"),
            ],
            "sources": [
                ("A neighbour", True, f"the source of {empty.number}, which goes first"),
                ("Plant sale", False, "has notes"),
            ],
        })
        page = self.client.get(self.page)
        self.assertContains(page, "6 records with no plants")
        self.assertContains(page, f'name="accessions" value="{empty.pk}" checked')
        self.assertContains(page, f'name="accessions" value="{noted.pk}">')
        self.assertContains(page, f'name="names" value="{cycad.pk}">')
        self.assertNotContains(page, "Platycerium ridleyi</label>")

    def test_deleting_them_asks_first_and_takes_accessions_before_names_and_sources(self):
        from django.contrib.admin.models import DELETION, LogEntry
        moss = Taxon.objects.create(full_name="Tillandsia usneoides")
        neighbour = Source.objects.create(name="A neighbour")
        empty = Accession.objects.create(year=2020, taxon=moss, source=neighbour, date_acquired=date(2020, 2, 2))
        asked = {"accessions": [empty.pk], "names": [moss.pk, self.fern.pk], "sources": [neighbour.pk]}
        page = self.client.get(reverse("delete_unused"), asked)
        for said in ("Delete 3 records with no plants?", "This cannot be undone.", f"Accession {empty.number}",
                     "The name Tillandsia usneoides", "The source A neighbour", "Delete 3 records"):
            self.assertContains(page, said)
        self.assertNotContains(page, "Platycerium")  # a name with a plant is not deleted, whatever was asked
        self.assertTrue(Accession.objects.filter(pk=empty.pk).exists())
        done = self.client.post(reverse("delete_unused"), asked, follow=True)
        self.assertRedirects(done, self.page + "#no-plants")
        self.assertContains(done, f"Deleted 3 records: {empty.number}, Tillandsia usneoides, A neighbour.")
        self.assertFalse(Accession.objects.filter(pk=empty.pk).exists())
        self.assertFalse(Taxon.objects.filter(pk=moss.pk).exists())
        self.assertFalse(Source.objects.filter(pk=neighbour.pk).exists())
        self.assertTrue(Taxon.objects.filter(pk=self.fern.pk).exists())
        self.assertEqual(Plant.objects.count(), 3)
        self.assertEqual(LogEntry.objects.filter(action_flag=DELETION).count(), 3)

    def test_a_name_is_kept_while_an_accession_still_has_it(self):
        moss = Taxon.objects.create(full_name="Tillandsia usneoides")
        empty = Accession.objects.create(year=2020, taxon=moss)
        done = self.client.post(reverse("delete_unused"), {"names": [moss.pk]}, follow=True)
        self.assertContains(done, "Kept, because an accession still uses it: Tillandsia usneoides.")
        self.assertTrue(Taxon.objects.filter(pk=moss.pk).exists())
        self.assertTrue(Accession.objects.filter(pk=empty.pk).exists())

    def test_with_nothing_ticked_nothing_is_asked(self):
        for send in (self.client.get, self.client.post):
            done = send(reverse("delete_unused"), follow=True)
            self.assertRedirects(done, self.page + "#no-plants")
            self.assertContains(done, "Nothing was ticked.")


def words(text):
    """A stand-in for what ai.py's call to the service returns when it is asked to
    proofread: the words and the whole response. No test here calls the real service."""
    return describer.Words(text=text), SimpleNamespace(model="test-model", usage=SimpleNamespace(input_tokens=1, output_tokens=1))


@override_settings(NUMBER_PREFIX="LR")
class DescribingTests(TestCase):
    """A description is proofread by the AI service from the Edit page, and never written by it."""

    TYPED = "The cacao tree bares its flowers on it's trunk. Its seeds is made into *chocolate*."
    CORRECTED = "The cacao tree bears its flowers on its trunk. Its seeds are made into *chocolate*."

    @classmethod
    def setUpTestData(cls):
        family = Family.objects.create(name="Malvaceae", group="eudicot")
        cls.cacao = Taxon.objects.create(
            full_name="Theobroma cacao", botanical_name="Theobroma cacao", family=family,
            common_name="cacao", native_range="Tropical America",
        )
        cls.plant = Plant.objects.create(accession=Accession.objects.create(year=2025, taxon=cls.cacao))
        cls.manager = user_with("manager", "change_plant", "change_accession", "change_taxon")
        cls.grower = user_with("grower", "change_plant")

    def setUp(self):
        self.client.force_login(self.manager)
        self.url = reverse("edit_plant", args=[self.plant.pk])
        # A key that is not real, and a guarantee that the real service is never called.
        self.ask = mock.Mock(return_value=words(self.CORRECTED))
        mock.patch.dict(ai._ASK, {("anthropic", "write"): self.ask, ("openai", "write"): self.ask}).start()
        mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "test-key-not-real"}).start()
        self.addCleanup(mock.patch.stopall)

    def values(self, **changes):
        """What the page would send back if only these boxes were changed."""
        form = self.client.get(self.url).context["form"]
        sent = {name: "" if form.initial.get(name) is None else form.initial[name] for name in form.fields}
        sent.update(changes)
        return sent

    def press(self, **changes):
        """Choose Proofread, the button under the description."""
        return self.client.post(self.url, self.values(describe="1", **changes))

    def saved(self):
        return Accession.objects.get(pk=self.plant.accession_id).description

    def test_the_button_is_under_the_description_and_only_proofreads(self):
        for description in ("", "Chocolate is made from its seeds."):
            Accession.objects.filter(pk=self.plant.accession_id).update(description=description)
            page = self.client.get(self.url)
            self.assertContains(page, 'name="describe"')
            self.assertContains(page, ">Proofread</button>")
            # Writing a description was offered for a day and taken out.
            self.assertNotContains(page, "Write a description")
            self.assertNotContains(page, "#}")  # a template comment of more than one line shows on the page
            # The line that counts the characters as they are typed, against what a card holds.
            self.assertContains(page, 'id="description-count"')
            self.assertContains(page, f"longest = {CARD_HOLDS};")
        # Without a key there is nothing to press, and the box is as it always was.
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": ""}):
            page = self.client.get(self.url)
        self.assertNotContains(page, 'name="describe"')
        self.assertContains(page, 'name="description"')
        self.assertContains(page, 'id="description-count"')  # the count is for a description written by hand
        # Nor for someone who may not change the acquisition, who has no description box.
        self.client.force_login(self.grower)
        page = self.client.get(self.url)
        self.assertNotContains(page, 'name="describe"')
        self.assertNotContains(page, 'name="description"')

    def test_an_empty_box_has_nothing_to_proofread_and_nothing_is_written(self):
        page = self.press(notes="kept")
        self.assertEqual(page.status_code, 200)
        self.ask.assert_not_called()
        self.assertEqual(page.context["described"], {"ok": False, "said": "There is nothing to proofread: the description is empty."})
        self.assertEqual(page.context["form"].initial["description"], "")
        self.assertEqual(page.context["form"].initial["notes"], "kept")
        self.assertEqual(self.press(description="  \n ").context["described"]["said"], "There is nothing to proofread: the description is empty.")
        self.ask.assert_not_called()
        self.assertFalse(hasattr(describer, "write"))

    def test_words_in_the_box_are_proofread_and_nothing_is_saved(self):
        page = self.press(description=f"  {self.TYPED}\n", common_name="cocoa tree", notes="kept")
        self.assertEqual(page.status_code, 200)
        model, instructions, request, answer = self.ask.call_args.args[1:]
        self.assertEqual((instructions, request), (describer.PROOFREAD, self.TYPED))  # the words alone go with it
        self.assertIs(answer, describer.Words)
        form = page.context["form"]
        self.assertEqual(form.initial["description"], self.CORRECTED)
        self.assertEqual((form.initial["notes"], form.initial["common_name"]), ("kept", "cocoa tree"))
        said = page.context["described"]
        self.assertTrue(said["ok"])
        self.assertEqual(said["said"], "Proofread by Anthropic's Claude: 3 changes. Nothing is saved until you choose Save.")
        # What changed is worked out here, word by word, and not taken on the service's word.
        self.assertEqual(said["changes"], ["“bares” to “bears”", "“it's” to “its”", "“is” to “are”"])
        self.assertContains(page, "<li>“bares” to “bears”</li>", html=True)
        self.assertContains(page, 'id="described"')
        self.assertNotContains(page, "Saving changes the name")
        # Nothing was saved: not the description, and not the other boxes either.
        self.assertEqual(self.saved(), "")
        self.assertEqual(Plant.objects.get(pk=self.plant.pk).notes, "")
        self.assertEqual(Taxon.objects.get(pk=self.cacao.pk).common_name, "cacao")
        # Save keeps it.
        self.client.post(self.url, self.values(description=self.CORRECTED))
        self.assertEqual(self.saved(), self.CORRECTED)

    def test_a_word_added_or_taken_out_is_listed_and_no_change_is_said_to_be_none(self):
        self.ask.return_value = words("The cacao tree bares its flowers on the trunk.")
        said = self.press(description="The cacao tree tree bares its flowers on trunk.").context["described"]
        self.assertEqual(said["changes"], ["took out “tree”", "added “the”"])
        self.assertIn("2 changes", said["said"])
        self.ask.return_value = words("One  change only.")
        self.assertIn("1 change.", self.press(description="One chnage only.").context["described"]["said"])
        self.assertIn("only the spacing was changed", self.press(description="One change only.").context["described"]["said"])
        # Nothing to correct.
        self.ask.return_value = words(self.CORRECTED)
        page = self.press(description=self.CORRECTED)
        self.assertEqual(page.context["described"], {"ok": True, "said": "Proofread by Anthropic's Claude, which found nothing to correct."})
        self.assertEqual(page.context["form"].initial["description"], self.CORRECTED)

    def test_a_proofreading_that_comes_back_rewritten_is_refused(self):
        text = "The cacao tree bares its flowers on it's trunk. Its seeds is made into chocolate."
        for rewrite in (
            "Chocolate comes from the seeds of this remarkable rainforest tree, whose flowers sprout directly from the bark.",
            "The cacao tree bears its flowers on its trunk.",
            text + " It was first grown in the upper Amazon more than five thousand years ago, and spread north.",
            "",
        ):
            self.ask.return_value = words(rewrite)
            page = self.press(description=text)
            said = page.context["described"]
            self.assertFalse(said["ok"])
            self.assertIn("came back as a rewrite", said["said"])
            self.assertEqual(page.context["form"].initial["description"], text)

    def test_a_failure_is_explained_and_loses_nothing_typed(self):
        with mock.patch.object(ai, "write", side_effect=ai.Failed("busy")):
            page = self.press(notes="kept", description="Typed and not saved.")
        self.assertEqual(page.context["described"], {"ok": False, "said": describer.PROBLEMS["busy"]})
        self.assertEqual(page.context["form"].initial["description"], "Typed and not saved.")
        self.assertEqual(page.context["form"].initial["notes"], "kept")
        self.assertEqual(set(describer.PROBLEMS), {"key", "permission", "busy", "slow", "unreachable", "other", "nothing"})
        # The service declining is a failure like any other.
        self.ask.return_value = (None, self.ask.return_value[1])
        self.assertEqual(self.press(description=self.TYPED).context["described"]["said"], describer.PROBLEMS["nothing"])
        # Without a key nothing is asked, and nor is anything by the service chosen if the key is for the other.
        asked = self.ask.call_count
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": ""}):
            self.assertIn("not set up", self.press(description=self.TYPED).context["described"]["said"])
        with override_settings(AI_SERVICE="openai"):
            self.assertIn("not set up", self.press(description=self.TYPED).context["described"]["said"])
        self.assertEqual(self.ask.call_count, asked)

    def test_only_someone_who_may_change_the_acquisition_can_ask(self):
        self.client.force_login(self.grower)
        self.client.post(self.url, self.values(describe="1", description=self.TYPED))
        self.ask.assert_not_called()
        self.assertEqual(self.saved(), "")

    def test_a_description_changed_puts_its_card_on_the_list_once_saved(self):
        def due():
            return self.client.get(reverse("cards")).context["due"]

        def mark_printed():
            accession = Accession.objects.get(pk=self.plant.accession_id)
            self.client.post(reverse("cards"), {f"card-{accession.pk}": accession.card_mark})
            self.assertEqual(due(), [])

        accession = self.plant.accession
        self.assertEqual(due(), [])  # no description, no card
        # A description typed and saved: a new card to print.
        self.client.post(self.url, self.values(description=self.TYPED))
        self.assertEqual(due(), [accession])
        self.assertContains(self.client.get(reverse("cards")), '<span class="tag">new</span>', html=True)
        mark_printed()
        # Proofread, and not yet saved: the card printed is still right.
        proofread = self.press().context["form"].initial["description"]
        self.assertEqual(proofread, self.CORRECTED)
        self.assertEqual(due(), [])
        # Saved: the card is due again, as changed.
        self.client.post(self.url, self.values(description=proofread))
        self.assertEqual(due(), [accession])
        self.assertContains(self.client.get(reverse("cards")), '<span class="tag warn">changed</span>', html=True)
        mark_printed()
        # A proofreading that found nothing to correct changes nothing, saved or not.
        self.client.post(self.url, self.values(description=self.press().context["form"].initial["description"]))
        self.assertEqual(due(), [])
        # A description changed by hand does the same as one changed by the button.
        self.client.post(self.url, self.values(description=proofread + " It is grown under shade."))
        self.assertEqual(due(), [accession])
        # Every plant of the accession leads to the one card: it is the accession's.
        sibling = Plant.objects.create(accession=accession)
        self.assertEqual(due(), [accession])
        self.assertEqual([plant.pk for plant in due()[0].living], [self.plant.pk, sibling.pk])

    def test_what_is_asked_for(self):
        """The points the author asked for, which a change of wording must not lose."""
        proofread = " ".join(describer.PROOFREAD.split())
        for said in ("spelling", "grammar and punctuation", "clumsily built", "Add nothing and cut nothing", "Do not check the facts", "Keep every asterisk"):
            self.assertIn(said, proofread)
