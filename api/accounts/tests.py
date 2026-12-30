from django.contrib.auth import get_user_model
from django.core.cache import cache
from rest_framework.authtoken.models import Token
from rest_framework.test import APITestCase

from core.models import Location, Organization, UserLocation

from .models import UserRole

User = get_user_model()

PIN = "493817"


class AccessTests(APITestCase):
    def setUp(self):
        cache.clear()  # login throttle counts live in the cache
        org = Organization.objects.create(name="SIR", slug="sir")
        self.here = Location.objects.create(organization=org, name="Here")
        self.there = Location.objects.create(organization=org, name="There")
        self.staff = self.make_user("+16476852746", UserRole.STAFF, self.here)
        self.manager = self.make_user("+16476852747", UserRole.MANAGER, self.here)
        self.admin = self.make_user("+16476852748", UserRole.ADMIN, self.here)
        self.outsider = self.make_user("+16476852749", UserRole.STAFF, self.there)

    def make_user(self, phone, role, location):
        user = User.objects.create_user(
            phone=phone, password=PIN, role=role, must_change_pin=False
        )
        UserLocation.objects.create(user=user, location=location)
        return user

    def sign_in(self, user):
        token, _ = Token.objects.get_or_create(user=user)
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")

    def create_user(self, **overrides):
        data = {"phone": "647-685-2750", "first_name": "Sam", "last_name": "Lee"}
        return self.client.post("/api/users/create/", {**data, **overrides})

    def test_staff_cannot_provision(self):
        self.sign_in(self.staff)
        for method, path in (
            ("get", "/api/users/"),
            ("post", "/api/users/create/"),
            ("post", f"/api/users/{self.outsider.pk}/deactivate/"),
            ("post", f"/api/users/{self.outsider.pk}/reset-pin/"),
        ):
            with self.subTest(path=path):
                self.assertEqual(getattr(self.client, method)(path).status_code, 403)

    def test_manager_cannot_create_manager_or_admin(self):
        self.sign_in(self.manager)
        for role in (UserRole.MANAGER, UserRole.ADMIN):
            with self.subTest(role=role):
                self.assertEqual(self.create_user(role=role).status_code, 400)

    def test_created_user_can_log_in_with_the_returned_pin(self):
        self.sign_in(self.manager)
        created = self.create_user()
        self.assertEqual(created.status_code, 201)
        self.assertEqual(created.data["role"], UserRole.STAFF)
        self.client.credentials()
        login = self.client.post(
            "/api/auth/login/",
            {"phone": "6476852750", "pin": created.data["initial_pin"]},
        )
        self.assertEqual(login.status_code, 200)
        self.assertTrue(login.data["user"]["must_change_pin"])

    def test_user_list_is_scoped_to_location(self):
        self.sign_in(self.manager)
        ids = {user["id"] for user in self.client.get("/api/users/").data}
        self.assertEqual(ids, {self.staff.pk, self.manager.pk, self.admin.pk})

    def test_three_phone_formats_reach_the_same_user(self):
        for phone in ("6476852746", "(647) 685-2746", "+1 647 685 2746"):
            with self.subTest(phone=phone):
                response = self.client.post(
                    "/api/auth/login/", {"phone": phone, "pin": PIN}
                )
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.data["user"]["id"], self.staff.pk)

    def test_must_change_pin_blocks_normal_endpoints(self):
        User.objects.filter(pk=self.staff.pk).update(must_change_pin=True)
        self.sign_in(self.staff)
        self.assertEqual(self.client.get("/api/templates/").status_code, 403)
        self.assertEqual(self.client.get("/api/auth/me/").status_code, 200)

    def test_deactivation_kills_the_token(self):
        self.sign_in(self.staff)
        staff_token = self.staff.auth_token.key
        self.sign_in(self.manager)
        response = self.client.post(f"/api/users/{self.staff.pk}/deactivate/")
        self.assertEqual(response.status_code, 204)
        self.assertFalse(Token.objects.filter(key=staff_token).exists())
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {staff_token}")
        self.assertEqual(self.client.get("/api/auth/me/").status_code, 401)

    def assert_manager_cannot_touch(self, target):
        self.sign_in(self.manager)
        for action in ("reset-pin", "deactivate"):
            with self.subTest(action=action):
                response = self.client.post(f"/api/users/{target.pk}/{action}/")
                self.assertIn(response.status_code, (403, 404))
        target.refresh_from_db()
        self.assertTrue(target.check_password(PIN))
        self.assertTrue(target.is_active)

    def test_manager_cannot_reset_or_deactivate_an_admin(self):
        self.assert_manager_cannot_touch(self.admin)

    def test_manager_cannot_reset_or_deactivate_another_manager(self):
        self.assert_manager_cannot_touch(
            self.make_user("+16476852751", UserRole.MANAGER, self.here)
        )

    def test_reset_pin_works_on_allowed_targets_and_kills_their_token(self):
        for actor, target in ((self.manager, self.staff), (self.admin, self.manager)):
            with self.subTest(actor=actor.role):
                Token.objects.get_or_create(user=target)
                self.sign_in(actor)
                response = self.client.post(f"/api/users/{target.pk}/reset-pin/")
                self.assertEqual(response.status_code, 200)
                target.refresh_from_db()
                self.assertTrue(target.check_password(response.data["initial_pin"]))
                self.assertTrue(target.must_change_pin)
                self.assertFalse(Token.objects.filter(user=target).exists())

    def test_manager_cannot_reset_or_deactivate_at_another_location(self):
        self.assert_manager_cannot_touch(self.outsider)

    def test_django_admin_can_give_a_user_a_location(self):
        boss = User.objects.create_superuser(
            phone="+16476852753", password=PIN, first_name="Jo", last_name="Day"
        )
        self.client.force_login(boss)
        path = f"/admin/accounts/user/{boss.pk}/change/"
        form = self.client.get(path).context["adminform"].form
        data = {k: v for k, v in form.initial.items() if v not in (None, False, [])}
        joined = form.initial["date_joined"]
        data.update({
            "date_joined_0": joined.date(),
            "date_joined_1": joined.time().replace(microsecond=0),
            "last_login_0": "", "last_login_1": "",
            "location_links-TOTAL_FORMS": 1,
            "location_links-INITIAL_FORMS": 0,
            "location_links-0-location": self.here.pk,
            "location_links-0-is_primary": "on",
        })
        self.assertEqual(self.client.post(path, data).status_code, 302)
        self.assertEqual(boss.location_links.get().location, self.here)

    def login(self, phone="6476852746", pin=PIN, **headers):
        return self.client.post(
            "/api/auth/login/", {"phone": phone, "pin": pin}, **headers
        )

    def test_login_limit_follows_the_phone_not_the_address(self):
        phones = ("6476852746", "(647) 685-2746", "+16476852746", "647.685.2746", "6476852746")
        for number, phone in enumerate(phones):
            response = self.login(phone, "000001", HTTP_X_FORWARDED_FOR=f"1.2.3.{number}")
            self.assertEqual(response.status_code, 400)
        self.assertEqual(self.login(HTTP_X_FORWARDED_FOR="9.9.9.9").status_code, 429)
        # A coworker on the same Wi-Fi is not affected.
        self.assertEqual(self.login("6476852747").status_code, 200)

    def test_address_limit_ignores_a_faked_address(self):
        codes = [
            self.login(f"64768530{n:02d}", HTTP_X_FORWARDED_FOR=f"1.2.3.{n}").status_code
            for n in range(31)
        ]
        self.assertEqual((codes[29], codes[30]), (400, 429))

    def test_malformed_login_is_refused(self):
        for body in ([], "x", {"phone": ["a"], "pin": PIN}, {}):
            with self.subTest(body=body):
                response = self.client.post("/api/auth/login/", body, format="json")
                self.assertEqual(response.status_code, 400)

    def test_names_are_required(self):
        self.sign_in(self.manager)
        for name in ({"first_name": ""}, {"last_name": " "}):
            with self.subTest(name=name):
                self.assertEqual(self.create_user(**name).status_code, 400)
        response = self.client.post("/api/users/create/", {"phone": "6476852750"})
        self.assertEqual(set(response.data), {"first_name", "last_name"})

    def test_manager_of_two_locations_chooses_one(self):
        third = Location.objects.create(
            organization=self.here.organization, name="Third"
        )
        UserLocation.objects.create(user=self.manager, location=third)
        self.sign_in(self.manager)
        for data in ({}, {"location": self.there.pk}):
            with self.subTest(data=data):
                self.assertEqual(set(self.create_user(**data).data), {"location"})
        created = self.create_user(location=third.pk)
        self.assertEqual(created.status_code, 201)
        user = User.objects.get(pk=created.data["id"])
        self.assertEqual(user.location_links.get().location, third)

    def test_deactivated_people_are_marked_in_the_list(self):
        self.sign_in(self.manager)
        self.client.post(f"/api/users/{self.staff.pk}/deactivate/")
        active = {u["id"]: u["is_active"] for u in self.client.get("/api/users/").data}
        self.assertFalse(active[self.staff.pk])
        self.assertTrue(active[self.manager.pk])

    def test_starting_pin_works_in_lowercase_and_can_log_out(self):
        self.sign_in(self.manager)
        pin = self.create_user().data["initial_pin"].lower()
        self.client.credentials()
        token = self.login("6476852750", pin).data["token"]
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token}")
        self.assertEqual(self.client.post("/api/auth/logout/").status_code, 204)
        self.client.credentials()
        token = self.login("6476852750", pin).data["token"]
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token}")
        response = self.client.post(
            "/api/auth/change-pin/", {"current_pin": pin, "new_pin": "805316"}
        )
        self.assertEqual(response.status_code, 200)


class UserAdminTests(APITestCase):
    def setUp(self):
        org = Organization.objects.create(name="SIR", slug="sir")
        self.locations = [
            Location.objects.create(organization=org, name=name) for name in ("A", "B")
        ]
        self.boss = User.objects.create_superuser(phone="+16476852753", password=PIN)
        self.user = User.objects.create_user(
            phone="+16476852746", password=PIN, first_name="Sam", last_name="Lee"
        )
        self.client.force_login(self.boss)
        self.path = f"/admin/accounts/user/{self.user.pk}"

    def save(self, **changes):
        form = self.client.get(f"{self.path}/change/").context["adminform"].form
        data = {k: v for k, v in form.initial.items() if v not in (None, False, [])}
        joined = form.initial["date_joined"]
        data.update({
            "date_joined_0": joined.date(),
            "date_joined_1": joined.time().replace(microsecond=0),
            "location_links-TOTAL_FORMS": 0,
            "location_links-INITIAL_FORMS": 0,
            **changes,
        })
        return self.client.post(
            f"{self.path}/change/", {k: v for k, v in data.items() if v is not None}
        )

    def test_password_change_and_deactivation_sign_the_person_out(self):
        for change in (
            lambda: self.client.post(
                f"{self.path}/password/",
                {"password1": "Zx82kfpq!", "password2": "Zx82kfpq!", "usable_password": "true"},
            ),
            lambda: self.save(is_active=None),
        ):
            Token.objects.create(user=self.user)
            self.assertEqual(change().status_code, 302)
            self.assertFalse(Token.objects.filter(user=self.user).exists())

    def test_other_edits_keep_the_person_signed_in(self):
        Token.objects.create(user=self.user)
        self.assertEqual(self.save(first_name="Samuel").status_code, 302)
        self.assertTrue(Token.objects.filter(user=self.user).exists())

    def test_only_one_primary_location(self):
        both = {
            "location_links-TOTAL_FORMS": 2,
            "location_links-0-location": self.locations[0].pk,
            "location_links-0-is_primary": "on",
            "location_links-1-location": self.locations[1].pk,
        }
        response = self.save(**both, **{"location_links-1-is_primary": "on"})
        self.assertContains(response, "Only one location can be the primary one.")
        self.assertEqual(self.save(**both).status_code, 302)
        self.assertEqual(self.user.location_links.count(), 2)

    def test_adding_a_user_needs_a_name(self):
        data = {
            "phone": "+16476852747", "role": "Staff", "password1": "Zx82kfpq!",
            "password2": "Zx82kfpq!", "usable_password": "true",
            "location_links-TOTAL_FORMS": 0, "location_links-INITIAL_FORMS": 0,
        }
        path = "/admin/accounts/user/add/"
        self.assertEqual(self.client.post(path, data).status_code, 200)
        data.update(first_name="Al", last_name="Roy")
        self.assertEqual(self.client.post(path, data).status_code, 302)
