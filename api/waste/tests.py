import os
import tempfile
from datetime import timedelta
from decimal import Decimal
from io import StringIO

from django.contrib.auth import get_user_model
from django.core.management import CommandError, call_command
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APITestCase

from accounts.models import UserRole
from core.models import Location, Organization, UserLocation
from core.utils import business_date_for

from .models import WasteEntry, WasteItem

User = get_user_model()


class WasteTests(APITestCase):
    def setUp(self):
        org = Organization.objects.create(name="SIR", slug="sir")
        self.here = Location.objects.create(organization=org, name="Here")
        self.there = Location.objects.create(organization=org, name="There")
        self.fries = self.make_item("Fries", self.here)
        self.user = self.make_user("+16476852746", UserRole.STAFF, self.here)
        self.coworker = self.make_user("+16476852747", UserRole.STAFF, self.here)
        self.supervisor = self.make_user("+16476852748", UserRole.SUPERVISOR, self.here)
        self.outsider = self.make_user("+16476852750", UserRole.ADMIN, self.there)

    def make_item(self, name, location, **extra):
        return WasteItem.objects.create(name=name, unit="kg", location=location, **extra)

    def make_user(self, phone, role, location=None):
        user = User.objects.create_user(phone=phone, role=role, must_change_pin=False)
        if location:
            UserLocation.objects.create(user=user, location=location)
        return user

    def log(self, quantity="2", user=None, item=None, **data):
        self.client.force_authenticate(user or self.user)
        item = item or self.fries
        return self.client.post(
            "/api/waste/", {"item": item.pk, "quantity": quantity, **data}
        )

    def act(self, action, user=None, entry=None, **data):
        self.client.force_authenticate(user or self.user)
        entry = entry or WasteEntry.objects.get(voided_at=None)
        return self.client.post(f"/api/waste/{entry.pk}/{action}/", data)

    def get(self, path="waste", user=None):
        self.client.force_authenticate(user or self.user)
        return self.client.get(f"/api/{path}/").data

    def test_server_sets_who_when_date_and_unit(self):
        before = timezone.now()
        response = self.log(
            recorded_by=self.coworker.pk,
            business_date="2020-01-01",
            recorded_at="2020-01-01T00:00Z",
            location=self.there.pk,
            unit="tonnes",
        )
        self.assertEqual(response.status_code, 201)
        entry = WasteEntry.objects.get()
        self.assertEqual(entry.recorded_by, self.user)
        self.assertEqual(entry.location, self.here)
        self.assertEqual(entry.business_date, business_date_for(self.here))
        self.assertGreaterEqual(entry.recorded_at, before)
        self.assertEqual(entry.unit, "kg")

    def test_same_item_can_be_logged_again(self):
        self.log("1")
        self.log("1")
        self.log("3", self.coworker)
        self.assertEqual(
            [(row["quantity"], row["recorded_by"]["id"]) for row in self.get()],
            [("3.00", self.coworker.pk), ("1.00", self.user.pk), ("1.00", self.user.pk)],
        )

    def test_bad_amounts_are_refused(self):
        for quantity in ("", "lots", "0", "-1", "NaN", "0.001", "1000000"):
            with self.subTest(quantity=quantity):
                self.assertEqual(self.log(quantity).status_code, 400)
        self.assertFalse(WasteEntry.objects.exists())

    def test_other_locations_and_retired_items_are_refused(self):
        theirs = self.make_item("Wings", self.there)
        retired = self.make_item("Soup", self.here, is_active=False)
        self.assertEqual(self.log(item=theirs).status_code, 400)
        self.assertEqual(self.log(item=retired).status_code, 400)
        self.assertEqual([row["name"] for row in self.get("waste-items")], ["Fries"])
        self.log()
        self.assertEqual(self.act("correct", self.outsider, quantity="1").status_code, 404)
        self.assertEqual(self.act("remove", self.outsider).status_code, 404)
        self.assertEqual(self.get(user=self.outsider), [])

    def test_user_without_a_location_sees_nothing(self):
        self.log()
        nobody = self.make_user("+16476852751", UserRole.ADMIN)
        self.assertEqual(self.get(user=nobody), [])
        self.assertEqual(self.get("waste-items", nobody), [])

    def test_correction_keeps_the_original(self):
        self.log("40", note="Dropped")
        response = self.act("correct", self.supervisor, quantity="4")
        self.assertEqual(response.status_code, 201)
        old, new = WasteEntry.objects.order_by("pk")
        self.assertEqual((old.quantity, old.recorded_by), (Decimal("40"), self.user))
        self.assertEqual(old.voided_by, self.supervisor)
        self.assertIsNotNone(old.voided_at)
        self.assertEqual((new.quantity, new.recorded_by), (Decimal("4"), self.supervisor))
        self.assertEqual((new.corrects, new.item, new.note), (old, self.fries, "Dropped"))
        self.assertEqual([row["id"] for row in self.get()], [new.pk])
        self.assertEqual(self.act("correct", entry=old, quantity="1").status_code, 409)
        self.assertEqual(self.act("remove", entry=old).status_code, 409)

    def test_bad_correction_changes_nothing(self):
        self.log()
        self.assertEqual(self.act("correct", quantity="0").status_code, 400)
        self.assertIsNone(WasteEntry.objects.get().voided_at)

    def test_removal_keeps_the_row(self):
        self.log()
        self.assertEqual(self.act("remove").status_code, 204)
        self.assertEqual(self.get(), [])
        self.assertEqual(WasteEntry.objects.get().voided_by, self.user)

    def test_who_can_change_an_entry(self):
        for action, success in (("correct", 201), ("remove", 204)):
            for user, expected in (
                (self.coworker, 403), (self.user, success), (self.supervisor, success),
            ):
                with self.subTest(action=action, role=user.role, own=user == self.user):
                    WasteEntry.objects.filter(voided_at=None).update(voided_at=timezone.now())
                    self.log()
                    self.assertEqual(
                        self.act(action, user, quantity="1").status_code, expected
                    )

    def test_past_days_are_locked_and_hidden(self):
        self.log()
        WasteEntry.objects.update(
            business_date=business_date_for(self.here) - timedelta(days=1)
        )
        self.assertEqual(self.act("correct", quantity="1").status_code, 409)
        self.assertEqual(self.act("remove").status_code, 409)
        self.assertEqual(self.get(), [])

    def test_changing_an_items_unit_does_not_rewrite_history(self):
        self.log()
        WasteItem.objects.update(unit="each")
        self.assertEqual(self.get()[0]["unit"], "kg")
        self.assertEqual(self.act("correct", quantity="1").data["unit"], "kg")
        self.assertEqual(self.log().data["unit"], "each")

    def test_list_queries_do_not_grow(self):
        for count in (1, 5):
            for _ in range(count):
                self.log()
            with self.assertNumQueries(2):
                self.get()

    def test_login_and_current_pin_are_required(self):
        self.client.force_authenticate(None)
        for path in ("waste", "waste-items"):
            self.assertEqual(self.client.get(f"/api/{path}/").status_code, 401)
        self.user.must_change_pin = True
        self.user.save()
        self.assertEqual(self.log().status_code, 403)

    def test_admin_cannot_change_entries(self):
        self.log()
        self.client.force_authenticate(None)
        self.client.force_login(
            User.objects.create_superuser(phone="+16476852752", password="493817")
        )
        base = "/admin/waste/wasteentry"
        pk = WasteEntry.objects.get().pk
        self.assertEqual(self.client.get(f"{base}/").status_code, 200)
        self.assertEqual(self.client.get(f"{base}/{pk}/change/").status_code, 200)
        self.assertEqual(self.client.get("/admin/waste/wasteitem/add/").status_code, 200)
        for path in (f"{base}/add/", f"{base}/{pk}/change/", f"{base}/{pk}/delete/"):
            with self.subTest(path=path):
                self.assertEqual(self.client.post(path, {"post": "yes"}).status_code, 403)


class ImportWasteItemsTests(TestCase):
    def setUp(self):
        org = Organization.objects.create(name="SIR", slug="sir")
        self.here = Location.objects.create(organization=org, name="Here")

    def run_import(self, text, encoding="utf-8"):
        with tempfile.NamedTemporaryFile("w", suffix=".csv", encoding=encoding, delete=False) as file:
            file.write(text)
        self.addCleanup(os.remove, file.name)
        call_command("import_waste_items", file.name, stdout=StringIO())

    def items(self):
        return list(WasteItem.objects.values_list("name", "unit", "is_active"))

    def test_running_again_updates_instead_of_duplicating(self):
        self.run_import("location,name,unit\nHere,Fries,kg\nhere, Wings ,each\n", "utf-8-sig")
        self.assertEqual(self.items(), [("Fries", "kg", True), ("Wings", "each", True)])
        WasteItem.objects.filter(name="Wings").update(is_active=False)
        self.run_import("location,name,unit\nHere,fries,portion\nHere,Wings,kg\n")
        self.assertEqual(self.items(), [("Fries", "portion", True), ("Wings", "kg", False)])

    def test_one_bad_row_imports_nothing(self):
        for bad in ("Nowhere,Wings,kg", "Here,,kg", "Here,Wings,", "Here,Wings"):
            with self.subTest(bad=bad), self.assertRaisesMessage(CommandError, "Line 3"):
                self.run_import(f"location,name,unit\nHere,Fries,kg\n{bad}\n")
            self.assertEqual(self.items(), [])

    def test_unreadable_files_are_explained(self):
        with self.assertRaisesMessage(CommandError, "Missing columns: unit"):
            self.run_import("location,name\nHere,Fries\n")
        with self.assertRaisesMessage(CommandError, "CSV UTF-8"):
            self.run_import("location,name,unit\nHere,Jalapeño,kg\n", "latin-1")
        with self.assertRaises(CommandError):
            call_command("import_waste_items", "/no/such/file.csv")
