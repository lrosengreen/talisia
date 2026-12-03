import sqlite3
import tempfile
from decimal import Decimal
from pathlib import Path

from django.contrib.auth.models import Permission, User
from django.core.management import call_command
from django.test import TestCase, TransactionTestCase
from django.urls import reverse
from django.utils import timezone

from .importer import ImportProblem, decode, run_import
from .models import Accession, Event, Family, Location, Plant, Taxon
from .names import clean_name, clean_range, parse_name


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
        self.assertEqual((first.number, second.number), ("2027-0001", "2027-0002"))
        plants = [Plant.objects.create(accession=first) for _ in range(2)]
        self.assertEqual([p.number for p in plants], ["2027-0001.01", "2027-0001.02"])

    def test_serials_restart_each_year(self):
        Accession.objects.create(year=2026, serial=41, taxon=self.taxon)
        self.assertEqual(Accession.objects.create(year=2026, taxon=self.taxon).number, "2026-0042")
        self.assertEqual(Accession.objects.create(year=2027, taxon=self.taxon).number, "2027-0001")

    def test_new_accessions_start_in_the_current_year(self):
        year = timezone.localdate().year
        self.assertEqual(Accession.objects.create(taxon=self.taxon).number, f"{year}-0001")
        self.client.force_login(User.objects.create_superuser("boss", password="x"))
        form = self.client.get(reverse("admin:collection_accession_add")).context["adminform"].form
        self.assertEqual(form["year"].value(), year)

    def test_loan_details_cleared_on_return(self):
        accession = Accession.objects.create(year=2027, taxon=self.taxon)
        plant = Plant.objects.create(accession=accession, status="on_loan", loan_borrower="Teaching lab")
        plant.status = "alive"
        plant.save()
        self.assertEqual(plant.loan_borrower, "")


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
        self.assertEqual([p.number for p in batch], ["2020-0001.01", "2020-0001.02"])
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
        self.assertEqual((number("1988"), number("1989")), ("2027-0001.01", "2027-0001.02"))
        self.assertEqual(number("1991"), "2027-0002.01")
        # Legacy numbers with a year keep it; serial-like years are not read as years.
        self.assertEqual(number("2019-31"), "2019-0031.01")
        self.assertEqual(number("2019-142"), "2019-0142.01")
        # A dated plant with a plain serial goes above the numbers already taken that year.
        self.assertEqual(number("3003"), "2019-0143.01")

        room = Plant.objects.get(legacy_number="1988").location
        self.assertEqual(room.path, "Greenhouse > R1")
        self.assertEqual(Family.objects.get(name="Piperaceae").group, "magnoliid")
        oak = Taxon.objects.get(full_name="Quercus durata")
        self.assertTrue(oak.california_native)
        self.assertEqual(oak.conservation_status, "CNPS 1B.2")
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
        self.assertEqual(self.client.get(reverse("plant_list")).status_code, 302)

    def test_list_hides_plants_that_left(self):
        self.client.force_login(self.worker)
        page = self.client.get(reverse("plant_list"))
        self.assertContains(page, "4 plants")
        self.assertNotContains(page, "Sambuca")
        self.assertContains(self.client.get(reverse("plant_list"), {"status": "all"}), "Sambuca")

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
        self.assertIn("2015-0001.01,2,Utricularia bisquamata", export)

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

    def test_bare_address_leads_to_the_collection(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response["Location"], "/collection/")

    def test_qr_address_leads_to_plant(self):
        plant = Plant.objects.first()
        self.client.force_login(self.worker)
        self.assertRedirects(self.client.get(f"/p/{plant.pk}"), plant.get_absolute_url())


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


def user_with(name, *codenames):
    user = User.objects.create_user(name, password="x", is_staff=True)
    user.user_permissions.add(*Permission.objects.filter(codename__in=codenames))
    return user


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

    def test_check_from_the_plant_page(self):
        self.client.force_login(self.checker)
        page = self.client.get(self.plant.get_absolute_url())
        self.assertContains(page, "Inventory check")
        url = reverse("plant_check", args=[self.plant.pk])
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
        self.assertNotContains(self.client.get(self.plant.get_absolute_url()), "Inventory check")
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

    def test_export_marks_plants_and_file_has_the_agreed_columns(self):
        self.assertContains(self.client.get(reverse("labels")), "4 of 4 plants need a label")
        self.client.post(reverse("labels"), {"action": "export", "location": str(self.bench.pk)})
        self.assertEqual(Plant.objects.filter(label_exported_on=self.today).count(), 2)
        self.assertContains(self.client.get(reverse("labels")), "2 of 4 plants need a label")

        rows = self.rows(self.client.get(reverse("labels"), {"download": self.today.isoformat()}))
        self.assertEqual(rows[0], [
            "scientific_name", "botanical_name", "cultivar", "common_name", "native_range",
            "accession_number", "qr_url",
        ])
        plant = Plant.objects.get(legacy_number="663")
        self.assertEqual(rows[1], [
            "Welwitschia mirabilis", "Welwitschia mirabilis", "", "", "Namibia",
            "2020-0001.01", f"https://talisia.org/p/{plant.pk}",
        ])
        self.assertEqual(len(rows), 3)

    def test_everywhere_skips_plants_that_left_and_undo_restores(self):
        self.client.post(reverse("labels"), {"action": "export"})
        self.assertEqual(Plant.objects.filter(label_exported_on=self.today).count(), 4)
        self.assertIsNone(Plant.objects.get(status="donated").label_exported_on)
        self.client.post(reverse("labels"), {"action": "undo", "date": self.today.isoformat()})
        self.assertFalse(Plant.objects.filter(label_exported_on__isnull=False).exists())

    def test_doubtful_names_and_other_encodings(self):
        Plant.objects.update(status="alive")
        response = self.client.get(reverse("plant_list"), {"format": "labels"})
        text = response.content.decode("utf-8-sig")
        self.assertIn("Coryanthes bruchmuelleri (?),Coryanthes bruchmuelleri,", text)
        self.assertIn("Iris × germanica 'Sambuca',Iris × germanica,'Sambuca',bearded iris", text)
        # An ad hoc file does not change which plants need a label.
        self.assertFalse(Plant.objects.filter(label_exported_on__isnull=False).exists())

        self.client.get(reverse("labels"), {"encoding": "cp1252"})
        windows = self.client.get(reverse("plant_list"), {"format": "labels"})
        self.assertIn("Iris × germanica", windows.content.decode("cp1252"))
        self.assertNotIn("Iris × germanica".encode("utf-8"), windows.content)

    def test_one_plant_can_be_put_back_on_the_list(self):
        plant = Plant.objects.get(legacy_number="663")
        Plant.objects.update(label_exported_on=self.today)
        self.client.post(reverse("plant_relabel", args=[plant.pk]))
        plant.refresh_from_db()
        self.assertIsNone(plant.label_exported_on)
        self.assertEqual(Plant.objects.filter(label_exported_on__isnull=True).count(), 1)

    def test_labels_need_permission(self):
        self.client.force_login(self.viewer)
        self.assertEqual(self.client.get(reverse("labels")).status_code, 403)
        self.assertEqual(self.client.post(reverse("labels"), {"action": "export"}).status_code, 403)
        self.assertFalse(Plant.objects.filter(label_exported_on__isnull=False).exists())
