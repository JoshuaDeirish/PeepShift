from django.contrib import admin
from core.admin import ReadOnlyAdminMixin

from .models import Equipment, TemperatureReading


@admin.register(Equipment)
class EquipmentAdmin(admin.ModelAdmin):
    list_display = ("name", "type", "min_temp", "max_temp", "location", "is_active")
    list_filter = ("location", "type", "is_active")
    search_fields = ("name",)
    list_editable = ("is_active",)


@admin.register(TemperatureReading)
class TemperatureReadingAdmin(ReadOnlyAdminMixin, admin.ModelAdmin):
    list_display = (
        "equipment",
        "temperature",
        "is_out_of_range",
        "period",
        "business_date",
        "recorded_by",
        "superseded_at",
    )
    list_filter = ("location", "equipment", "business_date")
    date_hierarchy = "business_date"

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("equipment", "recorded_by")
