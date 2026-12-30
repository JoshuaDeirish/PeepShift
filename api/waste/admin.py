from django.contrib import admin

from core.admin import ReadOnlyAdminMixin

from .models import WasteEntry, WasteItem


@admin.register(WasteItem)
class WasteItemAdmin(admin.ModelAdmin):
    list_display = ("name", "unit", "location", "is_active")
    list_filter = ("location", "is_active")
    search_fields = ("name",)
    list_editable = ("is_active",)
    exclude = ("cost_per_unit",)


@admin.register(WasteEntry)
class WasteEntryAdmin(ReadOnlyAdminMixin, admin.ModelAdmin):
    list_display = (
        "item",
        "quantity",
        "unit",
        "business_date",
        "recorded_by",
        "recorded_at",
        "voided_by",
        "voided_at",
    )
    list_filter = ("location", "business_date")
    search_fields = ("item__name",)
    date_hierarchy = "business_date"
    exclude = ("reason", "cost_at_entry")
    list_select_related = ("item", "recorded_by", "voided_by")
