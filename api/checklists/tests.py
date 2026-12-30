from datetime import date, datetime, timedelta, timezone as dt_timezone
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.test import APITestCase

from accounts.models import UserRole
from core.models import Location, Organization, UserLocation
from core.utils import business_date_for

from .models import (
    ChecklistRun,
    ChecklistTemplate,
    ItemCompletion,
    Station,
    TemplateItem,
    TemplateVersion,
)

User = get_user_model()


class RunTestCase(APITestCase):
    def setUp(self):
        org = Organization.objects.create(name="SIR", slug="sir")
        self.location = Location.objects.create(organization=org, name="Here")
        self.other_location = Location.objects.create(organization=org, name="There")
        self.grill = Station.objects.create(location=self.location, name="Grill")
        self.fry = Station.objects.create(location=self.location, name="Fry")
        self.template = ChecklistTemplate.objects.create(
            location=self.location, name="Closing"
        )
        self.user = User.objects.create_user(
            phone="+16476852746", password="493817", must_change_pin=False
        )
        UserLocation.objects.create(user=self.user, location=self.location)
        self.client.force_authenticate(self.user)

    def make_user(self, phone, role, location):
        user = User.objects.create_user(phone=phone, role=role, must_change_pin=False)
        UserLocation.objects.create(user=user, location=location)
        return user

    def publish(self, number, *stations):
        version = TemplateVersion.objects.create(
            template=self.template, version_number=number, published_at=timezone.now()
        )
        for station in stations:
            TemplateItem.objects.create(
                version=version, station=station, text=f"Clean {station} v{number}"
            )
        return version

    def start(self, station, **extra):
        return self.client.post("/api/runs/start/", {"station_id": station.pk, **extra})


class StartRunTests(RunTestCase):
    def test_creates_run_with_only_this_stations_items(self):
        self.publish(1, self.grill, self.fry)
        response = self.start(self.grill)
        self.assertEqual(response.status_code, 201)
        self.assertEqual([i["text"] for i in response.data["items"]], ["Clean Grill v1"])

    def test_starting_twice_returns_the_same_run(self):
        self.publish(1, self.grill)
        first, second = self.start(self.grill), self.start(self.grill)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(first.data["id"], second.data["id"])

    def test_mid_shift_republish_keeps_tonights_run(self):
        self.publish(1, self.grill)
        first = self.start(self.grill)
        self.publish(2, self.grill)
        second = self.start(self.grill)
        self.assertEqual(first.data, second.data)
        self.assertEqual(ChecklistRun.objects.count(), 1)

    def test_database_refuses_a_second_run_for_the_night(self):
        old, new = self.publish(1, self.grill), self.publish(2, self.grill)
        night = date(2026, 12, 29)
        ChecklistRun.objects.create(version=old, station=self.grill, business_date=night)
        with self.assertRaises(IntegrityError), transaction.atomic():
            ChecklistRun.objects.create(
                version=new, station=self.grill, business_date=night
            )

    def test_new_run_uses_latest_published_version_not_a_draft(self):
        self.publish(1, self.grill)
        latest = self.publish(2, self.grill)
        draft = self.publish(3, self.grill)
        TemplateVersion.objects.filter(pk=draft.pk).update(published_at=None)
        self.start(self.grill)
        self.assertEqual(ChecklistRun.objects.get().version, latest)

    def test_station_dropped_from_latest_version_is_refused(self):
        self.publish(1, self.grill, self.fry)
        self.publish(2, self.fry)
        self.assertEqual(self.start(self.grill).status_code, 400)
        self.assertFalse(ChecklistRun.objects.exists())

    def test_inactive_template_is_refused(self):
        self.publish(1, self.grill)
        ChecklistTemplate.objects.update(is_active=False)
        self.assertEqual(self.start(self.grill).status_code, 400)

    def test_other_location_and_inactive_stations_are_not_found(self):
        elsewhere = Station.objects.create(location=self.other_location, name="Grill")
        closed = Station.objects.create(
            location=self.location, name="Patio", is_active=False
        )
        self.assertEqual(self.start(elsewhere).status_code, 404)
        self.assertEqual(self.start(closed).status_code, 404)

    def test_client_cannot_choose_the_date(self):
        self.publish(1, self.grill)
        self.start(self.grill, business_date="2020-01-01")
        self.assertEqual(
            ChecklistRun.objects.get().business_date, business_date_for(self.location)
        )

    def test_after_midnight_belongs_to_the_previous_night(self):
        self.publish(1, self.grill)
        # 1:15am in Toronto on Dec 30
        now = datetime(2026, 12, 30, 6, 15, tzinfo=dt_timezone.utc)
        with patch("core.utils.timezone.now", return_value=now):
            response = self.start(self.grill)
        self.assertEqual(response.data["business_date"], "2026-12-29")


class CheckItemTests(RunTestCase):
    def setUp(self):
        super().setUp()
        version = self.publish(1, self.grill, self.fry)
        self.item = version.items.get(station=self.grill)
        self.fry_item = version.items.get(station=self.fry)
        self.run_id = self.start(self.grill).data["id"]
        self.coworker = self.make_user("+16476852747", UserRole.STAFF, self.location)
        self.supervisor = self.make_user(
            "+16476852748", UserRole.SUPERVISOR, self.location
        )

    def tap(self, action, user=None, item=None, **data):
        self.client.force_authenticate(user or self.user)
        item = item or self.item
        return self.client.post(f"/api/runs/{self.run_id}/items/{item.pk}/{action}/", data)

    def test_check_records_the_signed_in_user_whatever_is_sent(self):
        before = timezone.now()
        response = self.tap(
            "complete", completed_by=self.coworker.pk, completed_at="2020-01-01T00:00Z"
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["completion"]["completed_by"]["id"], self.user.pk)
        completion = ItemCompletion.objects.get()
        self.assertEqual(completion.completed_by, self.user)
        self.assertGreaterEqual(completion.completed_at, before)

    def test_first_person_keeps_the_credit(self):
        self.tap("complete")
        response = self.tap("complete", self.coworker)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["completion"]["completed_by"]["id"], self.user.pk)
        self.assertEqual(ItemCompletion.objects.count(), 1)

    def test_uncheck_and_recheck_keep_full_history(self):
        self.tap("complete")
        response = self.tap("uncomplete", self.supervisor)
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.data["completion"])
        self.assertEqual(self.tap("complete", self.coworker).status_code, 201)

        first, second = ItemCompletion.objects.order_by("pk")
        self.assertEqual(first.completed_by, self.user)
        self.assertEqual(first.uncompleted_by, self.supervisor)
        self.assertIsNotNone(first.uncompleted_at)
        self.assertEqual(second.completed_by, self.coworker)
        self.assertIsNone(second.uncompleted_at)

    def test_who_can_uncheck(self):
        manager = self.make_user("+16476852749", UserRole.MANAGER, self.location)
        admin = self.make_user("+16476852750", UserRole.ADMIN, self.location)
        for user, expected in (
            (self.coworker, 403),
            (self.user, 200),
            (self.supervisor, 200),
            (manager, 200),
            (admin, 200),
        ):
            with self.subTest(role=user.role, own=user == self.user):
                self.tap("complete")
                self.assertEqual(self.tap("uncomplete", user).status_code, expected)

    def test_unchecking_an_unchecked_item_changes_nothing(self):
        response = self.tap("uncomplete")
        self.assertEqual(response.status_code, 200)
        self.assertFalse(ItemCompletion.objects.exists())

    def test_item_from_another_station_or_version_is_not_found(self):
        newer = self.publish(2, self.grill).items.get()
        for item in (self.fry_item, newer):
            with self.subTest(item=item.text):
                self.assertEqual(self.tap("complete", item=item).status_code, 404)

    def test_other_location_cannot_reach_the_run(self):
        self.tap("complete")
        outsider = self.make_user("+16476852751", UserRole.ADMIN, self.other_location)
        for action in ("complete", "uncomplete"):
            with self.subTest(action=action):
                self.assertEqual(self.tap(action, outsider).status_code, 404)

    def assert_locked(self):
        for item, action in ((self.item, "uncomplete"), (self.item, "complete")):
            with self.subTest(action=action):
                response = self.tap(action, self.supervisor, item)
                self.assertEqual(response.status_code, 409)
        self.assertIsNone(ItemCompletion.objects.get().uncompleted_at)

    def test_signed_off_run_is_locked(self):
        self.tap("complete")
        ChecklistRun.objects.update(
            signed_off_at=timezone.now(), signed_off_by=self.supervisor
        )
        self.assert_locked()

    def test_last_nights_run_is_locked(self):
        self.tap("complete")
        run = ChecklistRun.objects.get()
        run.business_date -= timedelta(days=1)
        run.save()
        self.assert_locked()

    def test_run_shows_current_state_without_phone_numbers(self):
        self.tap("complete")
        self.client.force_authenticate(self.coworker)
        response = self.start(self.grill)
        completion = response.data["items"][0]["completion"]
        self.assertEqual(completion["completed_by"]["id"], self.user.pk)
        self.assertNotIn(str(self.user.phone), response.content.decode())
        self.tap("uncomplete")
        self.assertIsNone(self.start(self.grill).data["items"][0]["completion"])

    def test_database_allows_one_active_check_per_item(self):
        self.tap("complete")
        with self.assertRaises(IntegrityError), transaction.atomic():
            ItemCompletion.objects.create(
                run_id=self.run_id, item=self.item, completed_by=self.coworker
            )

    def test_admin_cannot_change_or_delete_records(self):
        self.tap("complete")
        self.client.force_authenticate(None)
        boss = User.objects.create_superuser(phone="+16476852752", password="493817")
        self.client.force_login(boss)
        completion = ItemCompletion.objects.get()
        base = "/admin/checklists"
        for path in (
            f"{base}/itemcompletion/add/",
            f"{base}/itemcompletion/{completion.pk}/delete/",
            f"{base}/checklistrun/{self.run_id}/delete/",
        ):
            with self.subTest(path=path):
                self.assertEqual(
                    self.client.post(path, {"post": "yes"}).status_code, 403
                )
        for change in (
            f"{base}/itemcompletion/{completion.pk}/change/",
            f"{base}/checklistrun/{self.run_id}/change/",
        ):
            with self.subTest(path=change):
                self.assertEqual(self.client.get(change).status_code, 200)
                self.assertEqual(self.client.post(change, {}).status_code, 403)
        self.assertTrue(ItemCompletion.objects.filter(pk=completion.pk).exists())


class SignOffTests(RunTestCase):
    def setUp(self):
        super().setUp()
        version = self.publish(1, self.grill, self.fry)
        self.item = version.items.get(station=self.grill)
        self.run_id = self.start(self.grill).data["id"]
        self.supervisor = self.make_user(
            "+16476852748", UserRole.SUPERVISOR, self.location
        )

    def tap(self, action, user=None):
        self.client.force_authenticate(user or self.user)
        return self.client.post(
            f"/api/runs/{self.run_id}/items/{self.item.pk}/{action}/"
        )

    def sign_off(self, user=None, **data):
        self.client.force_authenticate(user or self.supervisor)
        return self.client.post(f"/api/runs/{self.run_id}/sign-off/", data)

    def assert_not_signed_off(self):
        self.assertIsNone(ChecklistRun.objects.get().signed_off_at)

    def test_complete_run_needs_no_note(self):
        self.tap("complete")
        before = timezone.now()
        response = self.sign_off(
            signed_off_by=self.user.pk, signed_off_at="2020-01-01T00:00Z"
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["signed_off_by"]["id"], self.supervisor.pk)
        run = ChecklistRun.objects.get()
        self.assertEqual(run.signed_off_by, self.supervisor)
        self.assertGreaterEqual(run.signed_off_at, before)

    def test_incomplete_run_needs_one_note(self):
        for data in ({}, {"signoff_note": ""}, {"signoff_note": "   "}):
            with self.subTest(data=data):
                response = self.sign_off(**data)
                self.assertEqual(response.status_code, 400)
                self.assertIn("signoff_note", response.data)
        self.assert_not_signed_off()

        response = self.sign_off(signoff_note="Fryer was down")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["signoff_note"], "Fryer was down")
        self.assertEqual(ChecklistRun.objects.get().signoff_note, "Fryer was down")

    def test_unchecked_again_counts_as_incomplete(self):
        self.tap("complete")
        self.tap("uncomplete")
        self.assertEqual(self.sign_off().status_code, 400)
        self.assert_not_signed_off()

    def test_only_supervisors_and_above_can_sign_off(self):
        self.tap("complete")
        self.assertEqual(self.sign_off(self.user).status_code, 403)
        self.assert_not_signed_off()
        for number, role in enumerate((UserRole.MANAGER, UserRole.ADMIN)):
            with self.subTest(role=role):
                user = self.make_user(f"+1647685275{number}", role, self.location)
                self.assertEqual(self.sign_off(user).status_code, 200)
                ChecklistRun.objects.update(signed_off_at=None, signed_off_by=None)

    def test_must_change_pin_blocks_sign_off(self):
        self.tap("complete")
        self.supervisor.must_change_pin = True
        self.supervisor.save()
        self.assertEqual(self.sign_off().status_code, 403)
        self.assert_not_signed_off()

    def test_supervisor_who_did_the_work_can_sign_off(self):
        self.tap("complete", self.supervisor)
        self.assertEqual(self.sign_off().status_code, 200)

    def test_other_location_cannot_sign_off(self):
        outsider = self.make_user(
            "+16476852751", UserRole.SUPERVISOR, self.other_location
        )
        self.assertEqual(self.sign_off(outsider, signoff_note="x").status_code, 404)
        self.assert_not_signed_off()

    def test_sign_off_is_final(self):
        self.sign_off(signoff_note="Fryer was down")
        second = self.make_user("+16476852752", UserRole.ADMIN, self.location)
        self.assertEqual(self.sign_off(second, signoff_note="Edited").status_code, 409)
        self.assertEqual(self.tap("complete").status_code, 409)
        run = ChecklistRun.objects.get()
        self.assertEqual(run.signed_off_by, self.supervisor)
        self.assertEqual(run.signoff_note, "Fryer was down")

    def test_last_nights_run_cannot_be_signed_off(self):
        run = ChecklistRun.objects.get()
        run.business_date -= timedelta(days=1)
        run.save()
        self.assertEqual(self.sign_off(signoff_note="Late").status_code, 409)
        self.assert_not_signed_off()


class TemplateTests(RunTestCase):
    def test_list_shows_only_the_latest_published_version(self):
        self.publish(1, self.grill)
        self.publish(2, self.grill, self.fry)
        TemplateVersion.objects.create(template=self.template, version_number=3)
        ChecklistTemplate.objects.create(location=self.location, name="Draft only")
        closing, draft_only = self.client.get("/api/templates/").data
        self.assertEqual(closing["published_version"]["version_number"], 2)
        self.assertEqual(len(closing["published_version"]["items"]), 2)
        self.assertIsNone(draft_only["published_version"])

    def test_list_queries_do_not_grow(self):
        self.publish(1, self.grill)
        with self.assertNumQueries(4):
            self.client.get("/api/templates/")
        for number in range(3):
            self.template = ChecklistTemplate.objects.create(
                location=self.location, name=f"List {number}"
            )
            self.publish(1, self.grill, self.fry)
        with self.assertNumQueries(4):
            self.client.get("/api/templates/")

    def test_admin_copies_a_published_version_to_a_draft(self):
        original = self.publish(1, self.grill, self.fry)
        self.client.force_authenticate(None)
        self.client.force_login(
            User.objects.create_superuser(phone="+16476852752", password="493817")
        )
        path = "/admin/checklists/templateversion/"
        response = self.client.post(
            path, {"action": "copy_to_new_draft", "_selected_action": [original.pk]}
        )
        self.assertEqual(response.status_code, 302)
        draft = TemplateVersion.objects.get(version_number=2)
        self.assertFalse(draft.is_published)
        fields = ("station", "text", "order")
        self.assertEqual(
            list(draft.items.values_list(*fields)), list(original.items.values_list(*fields))
        )
        self.assertEqual(self.client.get(f"{path}{draft.pk}/change/").status_code, 200)
