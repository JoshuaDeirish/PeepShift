from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.test import APITestCase

from accounts.models import UserRole
from core.models import Location, Organization, UserLocation
from core.utils import business_date_for

from .models import Equipment, TemperatureReading

User = get_user_model()


class TemperatureTests(APITestCase):
    def setUp(self):
        org = Organization.objects.create(name="SIR", slug="sir")
        self.here = Location.objects.create(organization=org, name="Here")
        self.there = Location.objects.create(organization=org, name="There")
        self.fridge = self.make_fridge("Line fridge", self.here)
        self.user = self.make_user("+16476852746", UserRole.STAFF, self.here)
        self.coworker = self.make_user("+16476852747", UserRole.STAFF, self.here)
        self.supervisor = self.make_user("+16476852748", UserRole.SUPERVISOR, self.here)
        self.manager = self.make_user("+16476852749", UserRole.MANAGER, self.here)
        self.outsider = self.make_user("+16476852750", UserRole.ADMIN, self.there)

    def make_fridge(self, name, location, **extra):
        return Equipment.objects.create(
            name=name, location=location, min_temp=0, max_temp=4, **extra
        )

    def make_user(self, phone, role, location):
        user = User.objects.create_user(phone=phone, role=role, must_change_pin=False)
        UserLocation.objects.create(user=user, location=location)
        return user

    def record(self, temperature="3", period="morning", user=None, fridge=None, **data):
        self.client.force_authenticate(user or self.user)
        fridge = fridge or self.fridge
        return self.client.post(
            f"/api/equipment/{fridge.pk}/readings/",
            {"temperature": temperature, "period": period, **data},
        )

    def act(self, action, user=None, reading=None, **data):
        self.client.force_authenticate(user or self.user)
        reading = reading or TemperatureReading.objects.get(superseded_at=None)
        return self.client.post(f"/api/readings/{reading.pk}/{action}/", data)

    def sheet(self, user=None):
        self.client.force_authenticate(user or self.user)
        return self.client.get("/api/equipment/").data

    def move_to_yesterday(self):
        reading = TemperatureReading.objects.get()
        reading.business_date -= timedelta(days=1)
        reading.save()

    def test_server_sets_who_when_and_date(self):
        before = timezone.now()
        response = self.record(
            recorded_by=self.coworker.pk,
            business_date="2020-01-01",
            recorded_at="2020-01-01T00:00Z",
        )
        self.assertEqual(response.status_code, 201)
        reading = TemperatureReading.objects.get()
        self.assertEqual(reading.recorded_by, self.user)
        self.assertEqual(reading.location, self.here)
        self.assertEqual(reading.business_date, business_date_for(self.here))
        self.assertGreaterEqual(reading.recorded_at, before)

    def test_alert_only_outside_the_limits(self):
        for temperature, out in (
            ("0", False), ("4", False), ("4.1", True), ("-0.1", True),
        ):
            with self.subTest(temperature=temperature):
                TemperatureReading.objects.all().delete()
                response = self.record(temperature)
                self.assertEqual(response.status_code, 201)
                self.assertEqual(response.data["is_out_of_range"], out)
                if out:
                    self.assertIn("Line fridge", response.data["alert"])
                    self.assertIn("manager", response.data["alert"])
                else:
                    self.assertIsNone(response.data["alert"])

    def test_note_is_optional_and_can_follow_the_alert(self):
        self.record("9")
        response = self.act("note", corrective_action="Moved it to the walk-in")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            TemperatureReading.objects.get().corrective_action,
            "Moved it to the walk-in",
        )

    def test_note_rules(self):
        self.record("9")
        self.assertEqual(self.act("note", corrective_action=" ").status_code, 400)
        self.assertEqual(
            self.act("note", self.coworker, corrective_action="x").status_code, 403
        )
        self.act("note", corrective_action="First")
        self.assertEqual(self.act("note", corrective_action="Second").status_code, 409)
        self.assertEqual(TemperatureReading.objects.get().corrective_action, "First")

    def test_invalid_input_is_refused(self):
        for temperature, period in (("", "morning"), ("warm", "morning"), ("NaN", "morning"), ("3", "lunch")):
            with self.subTest(temperature=temperature, period=period):
                self.assertEqual(self.record(temperature, period).status_code, 400)
        self.assertFalse(TemperatureReading.objects.exists())

    def test_second_reading_for_the_same_log_is_refused(self):
        self.record("3")
        self.assertEqual(self.record("2", user=self.coworker).status_code, 409)
        self.assertEqual(TemperatureReading.objects.get().recorded_by, self.user)
        self.assertEqual(self.record("2", "night", self.coworker).status_code, 201)

    def test_correction_keeps_the_original(self):
        self.record("40")
        response = self.act("correct", self.supervisor, temperature="4")
        self.assertEqual(response.status_code, 201)
        self.assertIsNone(response.data["alert"])
        old, new = TemperatureReading.objects.order_by("pk")
        self.assertEqual((old.temperature, old.recorded_by), (Decimal("40"), self.user))
        self.assertIsNotNone(old.superseded_at)
        self.assertEqual((new.temperature, new.recorded_by), (Decimal("4"), self.supervisor))
        self.assertEqual(new.period, "morning")
        self.assertEqual(
            self.act("correct", reading=old, temperature="1").status_code, 409
        )

    def test_who_can_correct(self):
        for user, expected in (
            (self.coworker, 403), (self.user, 201), (self.supervisor, 201), (self.manager, 201),
        ):
            with self.subTest(role=user.role, own=user == self.user):
                TemperatureReading.objects.all().delete()
                self.record("3")
                self.assertEqual(
                    self.act("correct", user, temperature="2").status_code, expected
                )

    def test_yesterdays_reading_is_locked(self):
        self.record("9")
        self.move_to_yesterday()
        self.assertEqual(self.act("correct", temperature="2").status_code, 409)
        self.assertEqual(self.act("note", corrective_action="Late").status_code, 409)

    def test_other_location_and_inactive_equipment_are_not_found(self):
        retired = self.make_fridge("Old fridge", self.here, is_active=False)
        self.assertEqual(self.record(fridge=retired).status_code, 404)
        self.assertEqual(self.record(user=self.outsider).status_code, 404)
        self.record()
        self.assertEqual(self.act("correct", self.outsider, temperature="1").status_code, 404)
        self.assertEqual(self.act("note", self.outsider, corrective_action="x").status_code, 404)

    def test_sheet_shows_todays_current_readings_for_own_location(self):
        self.make_fridge("Theirs", self.there)
        self.record("40")
        self.act("correct", temperature="4")
        (row,) = self.sheet()
        self.assertEqual(row["name"], "Line fridge")
        self.assertEqual(row["readings"]["morning"]["temperature"], "4.00")
        self.assertEqual(row["readings"]["morning"]["recorded_by"]["id"], self.user.pk)
        self.assertIsNone(row["readings"]["night"])
        TemperatureReading.objects.filter(superseded_at=None).update(
            business_date=business_date_for(self.here) - timedelta(days=1)
        )
        self.assertIsNone(self.sheet()[0]["readings"]["morning"])

    def test_sheet_queries_do_not_grow_with_equipment(self):
        self.record()
        with self.assertNumQueries(3):
            self.sheet()
        for number in range(5):
            self.record(fridge=self.make_fridge(f"Fridge {number}", self.here))
        with self.assertNumQueries(3):
            self.sheet()

    def set_limits(self, user, **data):
        self.client.force_authenticate(user)
        return self.client.patch(f"/api/equipment/{self.fridge.pk}/", data)

    def test_changing_limits_does_not_rewrite_history(self):
        self.record("6")
        response = self.set_limits(self.manager, max_temp="8", name="Hacked")
        self.assertEqual(response.status_code, 200)
        self.fridge.refresh_from_db()
        self.assertEqual((self.fridge.max_temp, self.fridge.name), (8, "Line fridge"))
        self.assertTrue(TemperatureReading.objects.get().is_out_of_range)

    def test_limits_need_a_manager_and_must_make_sense(self):
        self.assertEqual(self.set_limits(self.supervisor, max_temp="8").status_code, 403)
        self.assertEqual(self.set_limits(self.outsider, max_temp="8").status_code, 404)
        self.assertEqual(self.set_limits(self.manager, max_temp="-1").status_code, 400)
        self.manager.must_change_pin = True
        self.manager.save()
        self.assertEqual(self.set_limits(self.manager, max_temp="8").status_code, 403)

    def test_database_allows_one_current_reading(self):
        self.record()
        with self.assertRaises(IntegrityError), transaction.atomic():
            TemperatureReading.objects.create(
                equipment=self.fridge, location=self.here, temperature=1,
                period="morning", business_date=business_date_for(self.here),
                recorded_by=self.coworker, is_out_of_range=False,
            )

    def test_admin_cannot_change_readings(self):
        self.record()
        self.client.force_authenticate(None)
        self.client.force_login(
            User.objects.create_superuser(phone="+16476852752", password="493817")
        )
        base = "/admin/temperatures/temperaturereading"
        pk = TemperatureReading.objects.get().pk
        self.assertEqual(self.client.get(f"{base}/").status_code, 200)
        self.assertEqual(self.client.get(f"{base}/{pk}/change/").status_code, 200)
        for path in (f"{base}/add/", f"{base}/{pk}/change/", f"{base}/{pk}/delete/"):
            with self.subTest(path=path):
                self.assertEqual(self.client.post(path, {"post": "yes"}).status_code, 403)

    def test_limits_the_wrong_way_round_are_refused_in_the_admin(self):
        self.fridge.full_clean()
        self.fridge.min_temp = 5
        with self.assertRaises(ValidationError):
            self.fridge.full_clean()
