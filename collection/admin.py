from django import forms
from django.conf import settings
from django.contrib import admin, messages
from django.contrib.admin import helpers
from django.contrib.admin.widgets import RelatedFieldWidgetWrapper
from django.contrib.auth import get_user_model
from django.contrib.auth.admin import UserAdmin
from django.http import HttpResponseRedirect
from django.template.response import TemplateResponse
from django.urls import reverse
from django.utils.formats import date_format
from django.utils.html import format_html, format_html_join
from django.utils.http import url_has_allowed_host_and_scheme

from . import choices, merging
from .logins import LoginForm
from .models import Accession, Event, Family, Location, LoginFailure, Photo, Plant, Source, Subcollection, Taxon

admin.site.site_header = "Talisia"
admin.site.site_title = "Talisia"
admin.site.index_title = "Collection records"
# The login screen counts wrong passwords and makes guessers wait. See logins.py.
admin.site.login_form = LoginForm

VALUE_FIELDS = ("value", "value_basis")


def without_empty_extra(fieldsets, obj):
    """The fieldsets, leaving out the box of imported leftovers when there are none.

    `extra` holds spreadsheet columns that had no field of their own. For a record made in
    Talisia it is empty, and an empty box showing "{}" only invites being cleared.
    """
    if obj is not None and obj.extra:
        return fieldsets
    return [
        (name, {**options, "fields": tuple(f for f in options["fields"] if f != "extra")})
        for name, options in fieldsets
    ]


def can_see_values(request):
    return request.user.has_perm("collection.view_values")


class NoDeleteBesideChoices:
    """Takes away the red cross that Django puts beside every box for choosing a record.

    The cross does not clear the box, or remove the row it is in. It deletes the record
    chosen in the box: the family, the location, the login. Beside the box that says who
    made a line of a plant's history it deleted that person's login, with one small
    question asked first. Nothing is ever deleted from beside a box now; a record is
    deleted from its own page. The pencil and the plus beside a box stay.
    """

    def formfield_for_dbfield(self, db_field, request, **kwargs):
        field = super().formfield_for_dbfield(db_field, request, **kwargs)
        if field is not None and isinstance(field.widget, RelatedFieldWidgetWrapper):
            field.widget.can_delete_related = False
        return field


class RecordAdmin(NoDeleteBesideChoices, admin.ModelAdmin):
    """What every editing screen for the collection's records starts from."""


class RecordRows(NoDeleteBesideChoices, admin.TabularInline):
    """What every table of rows inside an editing screen starts from."""


class Merging:
    """Adds "Merge selected" to a list: for records that turned out to be one.

    Two or more are ticked in the list. A page then shows them side by side and asks
    which to keep; the others are folded into it and removed. It takes the right to
    delete as well as to change, since records disappear. What is shown and what
    merging does is said by each list that uses this; the rules are in merging.py.

    Spring cleaning sends its pairs here too, ticked already, and is returned to when
    the merging is done or given up: the page it came from travels along as `next`.
    """

    actions = ["merge"]
    merge_columns = ()   # the headings of the table on the page that asks
    merge_explained = ""  # what will happen, said on that page

    def merge_row(self, record):
        """What the table shows for one record, and how much hangs on it: the one with
        the most is offered as the one to keep."""
        raise NotImplementedError

    def merge_refused(self, records):
        """Why these cannot be merged, if they cannot."""
        return ""

    def merge_records(self, request, keep, others):
        """Does it, and returns what to tell the person."""
        raise NotImplementedError

    def has_merge_permission(self, request):
        return self.has_change_permission(request) and self.has_delete_permission(request)

    @admin.action(description="Merge selected %(verbose_name_plural)s", permissions=["merge"])
    def merge(self, request, queryset):
        records = list(queryset)
        back = request.POST.get("next", "")
        if not url_has_allowed_host_and_scheme(back, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
            back = ""  # only ever a page of this site
        done_with = HttpResponseRedirect(back) if back else None  # None: back to the list
        refused = "Tick two or more to merge them." if len(records) < 2 else self.merge_refused(records)
        if refused:
            self.message_user(request, refused, messages.ERROR)
            return done_with
        keep = next((record for record in records if str(record.pk) == request.POST.get("keep")), None)
        if keep:
            others = [record for record in records if record != keep]
            names = ", ".join(str(other) for other in others)
            done = self.merge_records(request, keep, others)
            self.log_change(request, keep, f"Merged with {names}.")
            self.message_user(request, done, messages.SUCCESS)
            return done_with
        rows = [(record, *self.merge_row(record)) for record in records]
        return TemplateResponse(request, "admin/collection/merge.html", {
            **self.admin_site.each_context(request),
            "title": f"Merge {self.model._meta.verbose_name_plural}",
            "opts": self.model._meta,
            "columns": self.merge_columns,
            "rows": [(record, cells) for record, cells, _ in rows],
            "offered": max(rows, key=lambda row: row[2])[0],  # of equals, the first in the list
            "explained": self.merge_explained,
            "action_checkbox_name": helpers.ACTION_CHECKBOX_NAME,
            "back": back,
        })


class InCollectionFilter(admin.SimpleListFilter):
    """Hides dead, donated and removed plants unless asked for."""

    title = "status"
    parameter_name = "status"

    def lookups(self, request, model_admin):
        return [("all", "All")] + list(choices.STATUSES)

    def choices(self, changelist):
        yield {
            "selected": self.value() is None,
            "query_string": changelist.get_query_string(remove=[self.parameter_name]),
            "display": "In collection",
        }
        for value, label in self.lookup_choices:
            yield {
                "selected": self.value() == value,
                "query_string": changelist.get_query_string({self.parameter_name: value}),
                "display": label,
            }

    def queryset(self, request, queryset):
        if self.value() is None:
            return queryset.filter(status__in=choices.IN_COLLECTION)
        if self.value() == "all":
            return queryset
        return queryset.filter(status=self.value())


class NotInUseFilter(admin.SimpleListFilter):
    """Finds the records that nothing uses any more, to be ticked and deleted together.

    An accession is in use while it has a plant, a source or a name while it has an
    accession, a family while it has a name, and a location while a plant or another
    location is in it.
    """

    title = "use"
    parameter_name = "use"
    USED_BY = {
        Accession: ("plants",), Source: ("accessions",), Taxon: ("accessions",),
        Family: ("taxa",), Location: ("plants", "children"),
    }

    def lookups(self, request, model_admin):
        return [("none", "Not in use")]

    def queryset(self, request, queryset):
        if self.value() != "none":
            return queryset
        return queryset.filter(**{f"{used}__isnull": True for used in self.USED_BY[queryset.model]})


@admin.register(Family)
class FamilyAdmin(RecordAdmin):
    list_display = ("name", "group")
    list_filter = (NotInUseFilter, "group")
    search_fields = ("name",)


@admin.register(Taxon)
class TaxonAdmin(RecordAdmin):
    list_display = ("full_name", "common_name", "family", "name_status", "is_public")
    list_filter = (NotInUseFilter, "name_status", "is_hybrid", "california_native", "california_endemic", "is_public", "family__group")
    search_fields = ("full_name", "common_name", "family__name")
    autocomplete_fields = ("family", "accepted_taxon")
    fieldsets = [
        (None, {"fields": ("full_name", "botanical_name", "cultivar", "is_hybrid", "family")}),
        ("About", {"fields": (
            "common_name", "label_name", "native_range", ("california_native", "california_endemic"),
            "care_notes", "is_public",
        )}),
        ("Conservation", {"fields": (
            "conservation_status", "conservation_authority", "conservation_source",
            "conservation_note", "conservation_checked", "conservation_claimed",
        )}),
        ("Name checking", {"fields": ("name_status", "author", "rank", "powo_id", "accepted_taxon")}),
    ]


@admin.register(Source)
class SourceAdmin(Merging, RecordAdmin):
    list_display = ("name", "kind", "accession_count")
    list_filter = (NotInUseFilter, "kind")
    search_fields = ("name",)

    readonly_fields = ("accession_list",)

    @admin.display(description="accessions")
    def accession_count(self, obj):
        return obj.accessions.count()

    def get_fields(self, request, obj=None):
        fields = super().get_fields(request, obj)
        # A source being added has no accessions to show yet.
        return fields if obj else [field for field in fields if field != "accession_list"]

    @admin.display(description="accessions")
    def accession_list(self, source):
        """Everything that came from this source, on its own page: each accession, and
        its plants. A number opens the accession here in Edit records; a plant's number
        opens the plant's page. A plant no longer in the collection says so."""
        accessions = source.accessions.select_related("taxon").prefetch_related("plants")
        if not accessions:
            return "None yet."
        whole = '<td style="white-space:nowrap">{}</td>'  # a number or a date is not broken over two lines
        rows = format_html_join("", f"<tr>{whole}<td>{{}}</td>{whole}<td>{{}}</td></tr>", (
            (
                format_html(
                    '<a href="{}">{}</a>',
                    reverse("admin:collection_accession_change", args=[accession.pk]), accession.number,
                ),
                accession.taxon.full_name,
                # Written as on the plant list: 13 Oct 1989.
                date_format(accession.date_acquired, "j M Y") if accession.date_acquired
                else "no record of the date" if accession.date_unknown else "",
                format_html_join(", ", '<a href="{}">{}</a>{}', (
                    (plant.get_absolute_url(), plant.number,
                     "" if plant.in_collection else f" ({plant.get_status_display().lower()})")
                    for plant in accession.plants.all()
                )),
            )
            for accession in accessions
        ))
        return format_html(
            # On a phone the table is wider than the page, and slides sideways in its own box.
            '<div style="overflow-x:auto"><table><thead><tr><th>Number</th><th>Name</th>'
            "<th>Date acquired</th><th>Plants</th></tr></thead><tbody>{}</tbody></table></div>", rows,
        )

    # One source entered under two spellings.
    merge_columns = ("Name", "Kind", "Accessions")
    merge_explained = (
        "The one you keep keeps its name. The accessions of the others become its own, "
        "and the others are removed. A kind or notes that only another has are kept too."
    )

    def merge_row(self, source):
        count = source.accessions.count()
        return (source.name, source.get_kind_display(), count), count

    def merge_records(self, request, keep, others):
        moved = merging.merge_sources(keep, others)
        return (
            f"{', '.join(other.name for other in others)} merged into {keep.name}: "
            f"{moved} accession{'' if moved == 1 else 's'} changed source."
        )


@admin.register(Location)
class LocationAdmin(RecordAdmin):
    list_display = ("path", "kind", "is_public")
    list_filter = (NotInUseFilter, "kind", "is_public")
    search_fields = ("name",)
    autocomplete_fields = ("parent",)


@admin.register(Subcollection)
class SubcollectionAdmin(RecordAdmin):
    """The parts of the collection. A plant is passed from one to another on its own page,
    with Transfer, which also notes it in the plant's history."""

    list_display = ("name", "prefix", "plant_count")
    search_fields = ("name", "prefix")

    def get_readonly_fields(self, request, obj=None):
        fields = super().get_readonly_fields(request, obj)
        # The letters are in every number of its plants, and on their labels.
        if obj and obj.plants.exists():
            fields = (*fields, "prefix")
        return fields

    @admin.display(description="plants")
    def plant_count(self, obj):
        return obj.plants.count()


class PlantRowForm(forms.ModelForm):
    def has_changed(self):
        # A row added with "Add another Plant" is a new plant even when nothing is typed
        # in it. Left to itself, the editing screen quietly drops such a row.
        return self.instance._state.adding or super().has_changed()


class PlantInline(RecordRows):
    model = Plant
    form = PlantRowForm
    extra = 0
    fields = ("number", "legacy_number", "location", "status", "value", "notes")
    readonly_fields = ("number",)
    autocomplete_fields = ("location",)
    show_change_link = True

    def get_fields(self, request, obj=None):
        fields = super().get_fields(request, obj)
        return fields if can_see_values(request) else [f for f in fields if f not in VALUE_FIELDS]


@admin.register(Accession)
class AccessionAdmin(Merging, RecordAdmin):
    list_display = ("number", "taxon", "date_acquired", "source", "plant_count")
    list_filter = (NotInUseFilter, "year", "received_as")
    search_fields = ("number", "taxon__full_name", "taxon__common_name", "source__name")
    autocomplete_fields = ("taxon", "source")
    readonly_fields = ("number",)
    inlines = [PlantInline]
    fieldsets = [
        (None, {"fields": ("number", ("prefix", "year", "serial"), "taxon", "id_qualifier")}),
        ("Acquisition", {"fields": ("date_acquired", "date_unknown", "source", "received_as", "parentage", "description")}),
        ("Notes", {"fields": ("notes", "extra")}),
    ]

    def get_fieldsets(self, request, obj=None):
        return without_empty_extra(super().get_fieldsets(request, obj), obj)

    def get_readonly_fields(self, request, obj=None):
        fields = super().get_readonly_fields(request, obj)
        # A number does not change once given, except while the collection is first
        # being entered (TALISIA_NUMBERS_MAY_CHANGE; see settings.py).
        if obj and not settings.NUMBERS_MAY_CHANGE:
            fields = (*fields, "prefix", "year", "serial")
        return fields

    def get_form(self, request, obj=None, **kwargs):
        form = super().get_form(request, obj, **kwargs)
        if obj and "date_acquired" in form.base_fields:
            form.base_fields["date_acquired"].help_text = (
                "Changing this to another year gives the accession a new number in that year."
                if settings.NUMBERS_MAY_CHANGE else
                "The number stays as it is, whatever this date says."
            )
        return form

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        if obj.renumbered_from:
            messages.warning(request, (
                f"Renumbered {obj.renumbered_from} to {obj.number}. Its plants need new labels; "
                f"the old number still finds them."
            ))
        elif change and obj.date_acquired and obj.date_acquired.year != obj.year and "date_acquired" in form.changed_data:
            messages.info(request, (
                f"The acquisition date is in {obj.date_acquired.year}, but the number stays {obj.number}: "
                f"numbers no longer change."
            ))

    @admin.display(description="plants")
    def plant_count(self, obj):
        return obj.plants.count()

    # Plants entered as separate accessions that in fact arrived together.
    merge_columns = ("Number", "Name", "Date acquired", "Source", "Received as", "Plants")
    merge_explained = (
        "The one you keep keeps its number, and its plants keep theirs. The plants of the "
        "others take its number with the next free letters: they need new labels, their old "
        "numbers still find them, and their history says what happened. Where the one you "
        "keep has a blank (date, source, received as, parentage, description), it is filled "
        "from the others; notes are joined. The others are then removed, and their numbers "
        "are not given out again."
    )

    def merge_row(self, accession):
        plants = [plant.number for plant in accession.plants.all()]
        date = accession.date_acquired or ("no record of the date" if accession.date_unknown else "")
        return (
            accession.number, accession.taxon.full_name, date, accession.source or "",
            accession.get_received_as_display(), ", ".join(plants),
        ), len(plants)

    def merge_refused(self, accessions):
        names = sorted({accession.taxon.full_name for accession in accessions})
        if len(names) > 1:
            return (
                f"These accessions have different names ({'; '.join(names)}), and the plants of one "
                "accession share one name. If they are the same plant, correct the name first, with "
                "Edit on a plant's page, and then merge."
            )
        return ""

    def merge_records(self, request, keep, others):
        moved = merging.merge_accessions(keep, others, request.user)
        said = f"{', '.join(other.number for other in others)} merged into {keep.number}."
        if moved:
            said += " Renumbered, and needing new labels: " + ", ".join(
                f"{was} is now {plant.number}" for plant, was in moved
            ) + "."
        return said


class EventInline(RecordRows):
    model = Event
    extra = 0
    fields = ("date", "kind", "result", "note", "user")
    # Who made a line of the history is a fact about it, not something to choose.
    readonly_fields = ("user",)


@admin.register(Plant)
class PlantAdmin(RecordAdmin):
    list_display = ("number", "legacy_number", "taxon_name", "location", "status", "last_checked")
    list_filter = (
        InCollectionFilter, "subcollection", "location", "last_check_result", "accession__taxon__family__group",
    )
    search_fields = (
        "number", "legacy_number", "former_numbers",
        "accession__taxon__full_name", "accession__taxon__common_name",
        "accession__taxon__family__name",
    )
    list_select_related = ("accession__taxon", "location__parent")
    autocomplete_fields = ("accession", "location", "propagated_from")
    readonly_fields = ("number", "former_numbers", "id")
    inlines = [EventInline]
    fieldsets = [
        (None, {"fields": (
            "number", ("accession", "suffix"), "subcollection", "legacy_number", "former_numbers",
            "propagated_from",
        )}),
        ("Where and how it is", {"fields": (
            "location", "status", ("last_checked", "last_check_result"),
        )}),
        ("Value", {"fields": VALUE_FIELDS}),
        ("Label and public pages", {"fields": ("label_exported_on", "is_public", "id")}),
        ("Notes", {"fields": ("notes", "extra")}),
    ]

    @admin.display(description="name", ordering="accession__taxon__full_name")
    def taxon_name(self, obj):
        return obj.accession.taxon.full_name

    def save_formset(self, request, form, formset, change):
        # A line added to the history here is by the person adding it.
        for line in formset.save(commit=False):
            if isinstance(line, Event) and line._state.adding and line.user_id is None:
                line.user = request.user
            line.save()
        for gone in formset.deleted_objects:
            gone.delete()
        formset.save_m2m()

    def get_fieldsets(self, request, obj=None):
        fieldsets = without_empty_extra(super().get_fieldsets(request, obj), obj)
        if can_see_values(request):
            return fieldsets
        return [fs for fs in fieldsets if fs[0] != "Value"]

    def get_readonly_fields(self, request, obj=None):
        fields = super().get_readonly_fields(request, obj)
        # Moving a plant to another accession, or changing its letter, changes its number.
        if obj and not settings.NUMBERS_MAY_CHANGE:
            fields = (*fields, "accession", "suffix")
        if obj:
            # Changed on the plant's own page, with Transfer, which notes it in the history.
            fields = (*fields, "subcollection")
        return fields


@admin.register(Event)
class EventAdmin(RecordAdmin):
    list_display = ("date", "plant", "kind", "result", "user")
    list_filter = ("kind", "result")
    search_fields = ("plant__number", "plant__legacy_number", "note")
    autocomplete_fields = ("plant",)
    readonly_fields = ("user",)
    date_hierarchy = "date"

    def save_model(self, request, obj, form, change):
        if not change and obj.user_id is None:
            obj.user = request.user
        super().save_model(request, obj, form, change)


@admin.register(Photo)
class PhotoAdmin(RecordAdmin):
    """The list is narrow enough for a phone, where photos are gone through: a tick box,
    the photo small, and everything else about it in one cell beside it. Photos are
    ticked and then made public, made private or deleted with Action, several at a time."""

    list_display = ("picture", "about")
    list_display_links = None  # the number in `about` opens the record
    list_select_related = ("plant__accession__taxon", "added_by")
    # TEMPORARY: see visitor_photos.py. The "added by" choice is how visitors' photos are
    # found. Before, this was
    #   list_filter = ("is_public",)
    list_filter = ("is_public", "added_by")
    actions = ["make_public", "make_private"]
    search_fields = ("plant__number", "plant__legacy_number", "caption", "plant__accession__taxon__full_name")
    autocomplete_fields = ("plant",)
    readonly_fields = ("image", "small", "added_by")
    date_hierarchy = "date"

    @admin.display(description="picture")
    def picture(self, photo):
        return format_html(
            # Whole, never cut to a shape: it is being judged. A wide one is no wider than this.
            '<a href="{}"><img src="{}" alt="Open the photo" loading="lazy"'
            ' style="display:block;max-width:128px;max-height:96px;border-radius:4px"></a>',
            photo.get_absolute_url(), reverse("photo_file", args=[photo.pk, "small"]),
        )

    @admin.display(description="plant", ordering="plant__number")
    def about(self, photo):
        """Whose photo it is and what is recorded of it, one under the other, in the words
        of the photo's own page."""
        facts = [
            date_format(photo.date, "j M Y"),
            "on the public page" if photo.is_public else "private",
        ]
        if photo.added_by:
            facts.append(f"added by {photo.added_by}")
        return format_html(
            '<a href="{}"><b>{}</b></a><br>{}<br><span style="color:var(--muted)">{}</span>{}',
            reverse("admin:collection_photo_change", args=[photo.pk]), photo.plant.number,
            photo.plant.accession.taxon.full_name, " · ".join(facts),
            format_html("<br>{}", photo.caption) if photo.caption else "",
        )

    def _show(self, request, queryset, public):
        changed = 0
        for photo in queryset.filter(is_public=not public):
            photo.is_public = public
            photo.save(update_fields=["is_public", "updated"])
            self.log_change(request, photo, "Made public." if public else "Made private.")
            changed += 1
        now = "public" if public else "private"
        self.message_user(request, (
            f"{changed} photo{'' if changed == 1 else 's'} made {now}." if changed
            else f"Nothing changed: what was ticked was {now} already."
        ), messages.SUCCESS if changed else messages.WARNING)

    @admin.action(description="Make selected %(verbose_name_plural)s public", permissions=["change"])
    def make_public(self, request, queryset):
        self._show(request, queryset, True)

    @admin.action(description="Make selected %(verbose_name_plural)s private", permissions=["change"])
    def make_private(self, request, queryset):
        self._show(request, queryset, False)

    def has_add_permission(self, request):
        return False  # photos are added from the plant's page, which shrinks them first


@admin.register(LoginFailure)
class LoginFailureAdmin(RecordAdmin):
    """A list to look at. Deleting rows ends a wait early."""

    list_display = ("at", "username", "address")
    search_fields = ("username", "address")
    date_hierarchy = "at"

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


# Logins

User = get_user_model()


def administrators():
    """The logins that can do everything, and are in use."""
    return User.objects.filter(is_superuser=True, is_active=True)


def may_be_deleted(login, by):
    """Whether one login may delete another. Never itself: a person who deletes the login
    they are using is thrown out on the spot, with no way back in that they can reach.
    And never the last administrator, without whom nobody could put anything right."""
    if login.pk == by.pk:
        return False
    return not (login.is_superuser and login.is_active and administrators().count() <= 1)


class LoginAdmin(NoDeleteBesideChoices, UserAdmin):
    """Django's own screen for logins, with those two deletions refused."""

    def has_delete_permission(self, request, obj=None):
        allowed = super().has_delete_permission(request, obj)
        return allowed and (obj is None or may_be_deleted(obj, request.user))

    def delete_queryset(self, request, queryset):
        # "Delete selected" on the list of logins: the same two refusals, said aloud.
        kept = [login for login in queryset if not may_be_deleted(login, request.user)]
        for login in kept:
            why = "it is the login you are using" if login.pk == request.user.pk else "it is the last administrator"
            messages.error(request, f"{login.get_username()} was not deleted: {why}.")
        super().delete_queryset(request, queryset.exclude(pk__in=[login.pk for login in kept]))


admin.site.unregister(User)
admin.site.register(User, LoginAdmin)
