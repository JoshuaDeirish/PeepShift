from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models


class EquipmentType(models.TextChoices):
    FRIDGE = "fridge", "Fridge"
    FREEZER = "freezer", "Freezer"
    WALK_IN = "walk_in", "Walk-in"
    PREP_TABLE = "prep_table", "Prep table"
    OTHER = "other", "Other"


class Equipment(models.Model):
    location = models.ForeignKey(
        "core.Location", on_delete=models.PROTECT, related_name="equipment"
    )
    name = models.CharField(max_length=100)
    type = models.CharField(
        max_length=32, choices=EquipmentType.choices, default=EquipmentType.FRIDGE
    )
    min_temp = models.DecimalField(max_digits=5, decimal_places=2)
    max_temp = models.DecimalField(max_digits=5, decimal_places=2)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ("name",)
        constraints = [
            models.UniqueConstraint(
                fields=("location", "name"), name="unique_equipment_per_location"
            )
        ]

    def clean(self):
        # Either is None when its own field was already invalid.
        if None not in (self.min_temp, self.max_temp) and self.min_temp > self.max_temp:
            raise ValidationError(
                {"max_temp": "The highest temperature can't be below the lowest."}
            )

    def is_out_of_range(self, temperature):
        return not self.min_temp <= temperature <= self.max_temp

    def __str__(self):
        return self.name


class ReadingPeriod(models.TextChoices):
    MORNING = "morning", "Morning"
    NIGHT = "night", "Night"


class TemperatureReading(models.Model):
    location = models.ForeignKey(
        "core.Location", on_delete=models.PROTECT, related_name="temperature_readings"
    )
    equipment = models.ForeignKey(
        Equipment, on_delete=models.PROTECT, related_name="readings"
    )
    temperature = models.DecimalField(max_digits=5, decimal_places=2)
    period = models.CharField(max_length=16, choices=ReadingPeriod.choices)
    # Stored, not computed: changing a limit must not rewrite past readings.
    is_out_of_range = models.BooleanField(editable=False)
    business_date = models.DateField()
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="temperature_readings",
    )
    recorded_at = models.DateTimeField(auto_now_add=True)
    corrective_action = models.TextField(blank=True)
    # Set when a correction replaces this reading; the row is never deleted.
    superseded_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ("-business_date", "-recorded_at")
        indexes = [
            models.Index(fields=("equipment", "business_date")),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=("equipment", "business_date", "period"),
                condition=models.Q(superseded_at__isnull=True),
                name="unique_current_reading_per_equipment_per_period",
            )
        ]

    def __str__(self):
        return f"{self.equipment} — {self.temperature}"
