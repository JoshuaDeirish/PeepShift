import hashlib
import secrets

from django.conf import settings
from django.contrib.auth.models import AbstractUser, BaseUserManager
from django.db import models
from phonenumber_field.modelfields import PhoneNumberField

class UserRole(models.TextChoices):
    STAFF = "Staff", "staff"
    SUPERVISOR = "Supervisor", "supervisor"
    MANAGER = "Manager", "manager"
    ADMIN = "Admin", "admin"
class UserManager(BaseUserManager):
    def create_user(self, phone, password=None, **extra_fields):
        if not phone:
            raise ValueError("Users must have a phone number")

        extra_fields.setdefault("is_staff", False)
        extra_fields.setdefault("is_superuser", False)

        user = self.model(phone=phone, **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, phone, password=None, **extra_fields):
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        extra_fields.setdefault("role", UserRole.ADMIN)
        extra_fields.setdefault("must_change_pin", False)

        if extra_fields.get("is_staff") is not True:
            raise ValueError("Superuser must have is_staff=True")
        if extra_fields.get("is_superuser") is not True:
            raise ValueError("Superuser must have is_superuser=True")

        return self.create_user(phone, password, **extra_fields)


class User(AbstractUser):
    username = None
    phone = PhoneNumberField(unique=True)
    # Required: a sign-off by someone with no name is worthless.
    first_name = models.CharField("first name", max_length=150)
    last_name = models.CharField("last name", max_length=150)
    must_change_pin = models.BooleanField(default=True)
    role = models.CharField(
        max_length=32, choices=UserRole.choices, default=UserRole.STAFF
    )
    objects = UserManager()

    USERNAME_FIELD = "phone"
    REQUIRED_FIELDS = ["first_name", "last_name"]

    def __str__(self):
        return str(self.phone)


class Tablet(models.Model):
    """A shared tablet. Its key opens the list of names at one location, nothing else."""

    location = models.ForeignKey(
        "core.Location", on_delete=models.PROTECT, related_name="tablets"
    )
    name = models.CharField(max_length=100)
    key_hash = models.CharField(max_length=64, unique=True, editable=False)
    set_up_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    last_user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    turned_off_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
    )
    turned_off_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ("name", "id")

    def __str__(self):
        return f"{self.name} @ {self.location}"

    @staticmethod
    def new_key():
        return secrets.token_urlsafe(32)

    @staticmethod
    def hash_key(key):
        # A fast hash is enough: the key is long and random, unlike a PIN.
        return hashlib.sha256(key.encode()).hexdigest()
