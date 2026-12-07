from django import forms
from django.conf import settings
from django.contrib import admin, messages

from . import choices
from .logins import LoginForm
from .models import Accession, Event, Family, Location, LoginFailure, Photo, Plant, Source, Taxon

admin.site.site_header = "Talisia"
admin.site.site_title = "Talisia"
# "View site" in the editing screens goes straight to the plant list.
admin.site.site_url = "/collection/"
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


@admin.register(Family)
class FamilyAdmin(admin.ModelAdmin):
    list_display = ("name", "group")
    list_filter = ("group",)
    search_fields = ("name",)


@admin.register(Taxon)
class TaxonAdmin(admin.ModelAdmin):
    list_display = ("full_name", "common_name", "family", "name_status", "is_public")
    list_filter = ("name_status", "is_hybrid", "california_native", "is_public", "family__group")
    search_fields = ("full_name", "common_name", "family__name")
    autocomplete_fields = ("family", "accepted_taxon")
    fieldsets = [
        (None, {"fields": ("full_name", "botanical_name", "cultivar", "is_hybrid", "family")}),
        ("About", {"fields": (
            "common_name", "label_name", "native_range", "california_native", "care_notes", "is_public",
        )}),
        ("Conservation", {"fields": (
            "conservation_status", "conservation_authority", "conservation_source",
            "conservation_note", "conservation_checked",
        )}),
        ("Name checking", {"fields": ("name_status", "author", "rank", "powo_id", "accepted_taxon")}),
    ]


@admin.register(Source)
class SourceAdmin(admin.ModelAdmin):
    list_display = ("name", "kind")
    list_filter = ("kind",)
    search_fields = ("name",)


@admin.register(Location)
class LocationAdmin(admin.ModelAdmin):
    list_display = ("path", "kind")
    list_filter = ("kind",)
    search_fields = ("name",)
    autocomplete_fields = ("parent",)


class PlantRowForm(forms.ModelForm):
    def has_changed(self):
        # A row added with "Add another Plant" is a new plant even when nothing is typed
        # in it. Left to itself, the editing screen quietly drops such a row.
        return self.instance._state.adding or super().has_changed()


class PlantInline(admin.TabularInline):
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
class AccessionAdmin(admin.ModelAdmin):
    list_display = ("number", "taxon", "date_acquired", "source", "plant_count")
    list_filter = ("year", "received_as")
    search_fields = ("number", "taxon__full_name", "taxon__common_name", "source__name")
    autocomplete_fields = ("taxon", "source")
    readonly_fields = ("number",)
    inlines = [PlantInline]
    fieldsets = [
        (None, {"fields": ("number", ("prefix", "year", "serial"), "taxon", "id_qualifier")}),
        ("Acquisition", {"fields": ("date_acquired", "source", "received_as", "parentage", "description")}),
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


class EventInline(admin.TabularInline):
    model = Event
    extra = 0
    fields = ("date", "kind", "result", "note", "user")


@admin.register(Plant)
class PlantAdmin(admin.ModelAdmin):
    list_display = ("number", "legacy_number", "taxon_name", "location", "status", "last_checked")
    list_filter = (
        InCollectionFilter, "location", "last_check_result", "accession__taxon__family__group",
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
            "number", ("accession", "suffix"), "legacy_number", "former_numbers", "propagated_from",
        )}),
        ("Where and how it is", {"fields": (
            "location", "status", ("last_checked", "last_check_result"),
        )}),
        ("Value", {"fields": VALUE_FIELDS}),
        ("Map position", {"classes": ("collapse",), "fields": (
            ("latitude", "longitude"), "gps_accuracy_m",
        )}),
        ("Label and public pages", {"fields": ("label_exported_on", "is_public", "id")}),
        ("Notes", {"fields": ("notes", "extra")}),
    ]

    @admin.display(description="name", ordering="accession__taxon__full_name")
    def taxon_name(self, obj):
        return obj.accession.taxon.full_name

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
        return fields


@admin.register(Event)
class EventAdmin(admin.ModelAdmin):
    list_display = ("date", "plant", "kind", "result", "user")
    list_filter = ("kind", "result")
    search_fields = ("plant__number", "plant__legacy_number", "note")
    autocomplete_fields = ("plant",)
    date_hierarchy = "date"


@admin.register(Photo)
class PhotoAdmin(admin.ModelAdmin):
    list_display = ("plant", "date", "caption", "is_public", "added_by")
    list_filter = ("is_public",)
    search_fields = ("plant__number", "plant__legacy_number", "caption", "plant__accession__taxon__full_name")
    autocomplete_fields = ("plant",)
    readonly_fields = ("image", "small", "added_by")
    date_hierarchy = "date"

    def has_add_permission(self, request):
        return False  # photos are added from the plant's page, which shrinks them first


@admin.register(LoginFailure)
class LoginFailureAdmin(admin.ModelAdmin):
    """A list to look at. Deleting rows ends a wait early."""

    list_display = ("at", "username", "address")
    search_fields = ("username", "address")
    date_hierarchy = "at"

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False
