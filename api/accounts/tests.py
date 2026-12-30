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
        boss = User.objects.create_superuser(phone="+16476852753", password=PIN)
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
