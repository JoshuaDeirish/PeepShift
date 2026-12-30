from django.contrib.auth import get_user_model
from django.core.cache import cache
from rest_framework.authtoken.models import Token
from rest_framework.test import APITestCase

from core.models import Location, Organization, UserLocation

from .models import Tablet, UserRole

User = get_user_model()

PIN = "493817"


class TabletTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        org = Organization.objects.create(name="SIR", slug="sir")
        cls.here = Location.objects.create(organization=org, name="Here")
        cls.there = Location.objects.create(organization=org, name="There")
        cls.staff = cls.make_user("+16476852746", UserRole.STAFF, cls.here, "Sam")
        cls.manager = cls.make_user("+16476852747", UserRole.MANAGER, cls.here, "Max")
        cls.outsider = cls.make_user("+16476852749", UserRole.STAFF, cls.there, "Ola")

    @classmethod
    def make_user(cls, phone, role, location, first_name):
        user = User.objects.create_user(
            phone=phone, password=PIN, role=role, must_change_pin=False,
            first_name=first_name, last_name="Lee",
        )
        UserLocation.objects.create(user=user, location=location)
        return user

    def setUp(self):
        cache.clear()  # login throttle counts live in the cache

    def sign_in(self, user):
        token, _ = Token.objects.get_or_create(user=user)
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")

    def set_up(self, **data):
        self.sign_in(self.manager)
        response = self.client.post("/api/tablets/", {"name": "Line", **data})
        self.client.credentials()
        return response

    def login(self, key, user=None, pin=PIN, **extra):
        return self.client.post(
            "/api/auth/login/",
            {"user": (user or self.staff).pk, "pin": pin, **extra},
            format="json",
            HTTP_X_TABLET_KEY=key,
        )

    def people(self, key):
        return self.client.get("/api/tablets/people/", HTTP_X_TABLET_KEY=key)

    def turn_off(self, pk, actor=None):
        self.sign_in(actor or self.manager)
        response = self.client.post(f"/api/tablets/{pk}/turn-off/")
        self.client.credentials()
        return response

    def test_only_managers_manage_tablets(self):
        pk = self.set_up().data["id"]
        for user, code in ((None, 401), (self.staff, 403)):
            if user:
                self.sign_in(user)
            for method, path in (
                ("get", "/api/tablets/"),
                ("post", "/api/tablets/"),
                ("post", f"/api/tablets/{pk}/turn-off/"),
            ):
                with self.subTest(user=user, method=method, path=path):
                    response = getattr(self.client, method)(path)
                    self.assertEqual(response.status_code, code)

    def test_key_is_shown_once_and_only_its_hash_is_stored(self):
        created = self.set_up()
        self.assertEqual(created.status_code, 201)
        tablet = Tablet.objects.get()
        self.assertEqual((tablet.location, tablet.set_up_by), (self.here, self.manager))
        self.assertNotIn(created.data["key"], str(Tablet.objects.values().get()))
        self.sign_in(self.manager)
        listed = self.client.get("/api/tablets/").data
        self.assertEqual([t["id"] for t in listed], [tablet.pk])
        self.assertNotIn("key", listed[0])

    def test_manager_of_two_locations_chooses_their_own(self):
        third = Location.objects.create(organization=self.here.organization, name="Third")
        UserLocation.objects.create(user=self.manager, location=third)
        for data in ({}, {"location": self.there.pk}):
            with self.subTest(data=data):
                self.assertEqual(set(self.set_up(**data).data), {"location"})
        self.assertEqual(self.set_up(location=third.pk).status_code, 201)
        self.assertEqual(Tablet.objects.get().location, third)

    def test_people_are_active_coworkers_without_phone_numbers(self):
        gone = self.make_user("+16476852750", UserRole.STAFF, self.here, "Gus")
        User.objects.filter(pk=gone.pk).update(is_active=False)
        response = self.people(self.set_up().data["key"])
        self.assertEqual(response.data["location"], "Here")
        self.assertEqual(
            [dict(person) for person in response.data["people"]],
            [
                {"id": self.manager.pk, "first_name": "Max", "last_name": "Lee"},
                {"id": self.staff.pk, "first_name": "Sam", "last_name": "Lee"},
            ],
        )

    def test_people_need_a_tablet_key(self):
        self.set_up()
        self.sign_in(self.manager)  # being signed in is not enough
        self.assertEqual(self.client.get("/api/tablets/people/").status_code, 403)
        for key in ("", "wrong", Tablet.objects.get().key_hash):
            with self.subTest(key=key):
                self.assertEqual(self.people(key).status_code, 403)

    def test_signing_in_by_name(self):
        key = self.set_up().data["key"]
        response = self.login(key)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["user"]["id"], self.staff.pk)
        self.assertEqual(response.data["token"], Token.objects.get(user=self.staff).key)
        self.assertEqual(self.login(key, pin="000001").status_code, 400)

    def test_signing_in_by_name_keeps_the_phone_signed_in(self):
        phone_token = Token.objects.create(user=self.staff).key
        self.assertEqual(self.login(self.set_up().data["key"]).data["token"], phone_token)

    def test_name_sign_in_needs_a_working_key(self):
        self.set_up()
        for key in ("", "wrong"):
            with self.subTest(key=key):
                self.assertEqual(self.login(key).status_code, 403)
        self.assertFalse(Token.objects.filter(user=self.staff).exists())

    def test_only_active_people_from_this_location_can_sign_in(self):
        key = self.set_up().data["key"]
        User.objects.filter(pk=self.staff.pk).update(is_active=False)
        for user in (self.outsider, self.staff):
            with self.subTest(user=user.first_name):
                self.assertEqual(self.login(key, user).status_code, 400)

    def test_malformed_name_sign_in_is_refused(self):
        key = self.set_up().data["key"]
        for body in (
            '{"user": "x", "pin": "1"}', '{"user": null, "pin": "1"}',
            '{"user": [1], "pin": "1"}', '{"user": {}, "pin": "1"}',
            '{"user": 1e999, "pin": "1"}', '{"user": 99999999999999999999, "pin": "1"}',
            f'{{"user": {self.staff.pk}}}',
        ):
            with self.subTest(body=body):
                response = self.client.post(
                    "/api/auth/login/", body, content_type="application/json",
                    HTTP_X_TABLET_KEY=key,
                )
                self.assertEqual(response.status_code, 400)

    def test_tries_are_counted_together_for_phone_and_tablet(self):
        key = self.set_up().data["key"]
        pk = self.staff.pk
        for number, user in enumerate((pk, str(pk), f" {pk}")):
            # A made-up phone number sent along must not hide who is being tried.
            response = self.client.post(
                "/api/auth/login/",
                {"user": user, "phone": f"647685300{number}", "pin": "000001"},
                format="json",
                HTTP_X_TABLET_KEY=key,
            )
            self.assertEqual(response.status_code, 400)
        for _ in range(2):
            response = self.client.post(
                "/api/auth/login/", {"phone": "6476852746", "pin": "000001"}
            )
            self.assertEqual(response.status_code, 400)
        self.assertEqual(self.login(key).status_code, 429)
        self.assertEqual(self.login(key, self.manager).status_code, 200)

    def test_turning_off_stops_the_key_and_signs_out_the_last_person(self):
        created = self.set_up().data
        self.login(created["key"])
        self.assertEqual(self.turn_off(created["id"]).status_code, 204)
        self.assertFalse(Token.objects.filter(user=self.staff).exists())
        self.assertTrue(Token.objects.filter(user=self.manager).exists())
        self.assertEqual(self.people(created["key"]).status_code, 403)
        self.assertEqual(self.login(created["key"]).status_code, 403)
        tablet = Tablet.objects.get()
        self.assertEqual(tablet.turned_off_by, self.manager)

        # Turning it off again changes nothing.
        token = Token.objects.create(user=self.staff)
        self.assertEqual(self.turn_off(created["id"]).status_code, 204)
        self.assertTrue(Token.objects.filter(pk=token.pk).exists())
        self.assertEqual(Tablet.objects.get().turned_off_at, tablet.turned_off_at)
        self.sign_in(self.manager)
        self.assertEqual(self.client.get("/api/tablets/").data, [])

    def test_a_tablet_nobody_used_signs_out_who_set_it_up(self):
        self.turn_off(self.set_up().data["id"])
        self.assertFalse(Token.objects.filter(user=self.manager).exists())

    def test_other_locations_tablets_are_out_of_reach(self):
        pk = self.set_up().data["id"]
        boss = self.make_user("+16476852751", UserRole.MANAGER, self.there, "Bea")
        self.assertEqual(self.turn_off(pk, boss).status_code, 404)
        self.sign_in(boss)
        self.assertEqual(self.client.get("/api/tablets/").data, [])
        self.assertIsNone(Tablet.objects.get().turned_off_at)

    def test_django_admin_shows_tablets_read_only_without_the_hash(self):
        pk = self.set_up().data["id"]
        self.client.force_login(User.objects.create_superuser(
            phone="+16476852753", password=PIN, first_name="Jo", last_name="Day"
        ))
        path = f"/admin/accounts/tablet/{pk}/change/"
        self.assertNotContains(self.client.get(path), Tablet.objects.get().key_hash)
        self.assertEqual(self.client.post(path, {"name": "x"}).status_code, 403)
