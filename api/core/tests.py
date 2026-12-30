from django.core.exceptions import ValidationError
from django.test import TestCase

from .models import Location, Organization


class LocationTests(TestCase):
    def test_bad_timezone_and_cutoff_are_refused(self):
        org = Organization.objects.create(name="SIR", slug="sir")
        Location(organization=org, name="Here").full_clean()
        for bad in (
            {"timezone": "Toronto"}, {"timezone": ""}, {"business_day_cutoff_hour": 24},
        ):
            with self.subTest(bad=bad), self.assertRaises(ValidationError):
                Location(organization=org, name="Here", **bad).full_clean()
