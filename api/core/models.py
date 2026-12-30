from zoneinfo import available_timezones

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator
from django.db import models


def validate_timezone(value):
    if value not in available_timezones():
        raise ValidationError("Use a full timezone name, such as America/Toronto.")


class Organization(models.Model):
    name = models.CharField(max_length=100)
    slug = models.SlugField(max_length=100, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("name",)

    def __str__(self):
        return self.name


class Location(models.Model):
    organization = models.ForeignKey(
        Organization,
        on_delete=models.PROTECT,
        related_name="locations",
    )
    name = models.CharField(max_length=100)
    address = models.CharField(max_length=255, blank=True)
    timezone = models.CharField(
        max_length=64, default="America/Toronto", validators=[validate_timezone]
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    business_day_cutoff_hour = models.PositiveSmallIntegerField(
        default=4, validators=[MaxValueValidator(23)]
    )

    class Meta:
        ordering = ("name",)

    def __str__(self):
        return self.name


class UserLocation(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="location_links",
    )
    location = models.ForeignKey(
        Location,
        on_delete=models.PROTECT,
        related_name="user_links",
    )
    is_primary = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=("user", "location"),
                name="unique_user_location",
            )
        ]

    def __str__(self):
        return f"{self.user} @ {self.location}"