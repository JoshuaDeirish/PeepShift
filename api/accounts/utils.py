import secrets

import phonenumbers
from django.contrib.auth import get_user_model

from .models import Tablet

User = get_user_model()


def normalize_phone(value):
    """Return the number as E.164, or None if it isn't a valid phone number."""
    try:
        parsed = phonenumbers.parse(value, "CA")
    except phonenumbers.NumberParseException:
        return None
    if not phonenumbers.is_valid_number(parsed):
        return None
    return phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.E164)


def generate_initial_pin(first_name, last_name, phone):
    digits = "".join(c for c in str(phone) if c.isdigit())
    last_four = digits[-4:] if len(digits) >= 4 else digits.rjust(4, "0")

    initials = (
        (first_name[:1] + last_name[:1]).upper()
        if first_name and last_name
        else f"{secrets.randbelow(100):02d}"
    )
    return f"{initials}{last_four}"


def tablet_for(request):
    """The working tablet this request comes from, or None."""
    key = request.headers.get("X-Tablet-Key")
    if not key:
        return None
    return (
        Tablet.objects.filter(key_hash=Tablet.hash_key(key), turned_off_at=None)
        .select_related("location")
        .first()
    )


def people_at(location):
    return User.objects.filter(
        is_active=True, location_links__location=location
    ).order_by("first_name", "last_name", "id")


def login_phone(request):
    """The phone number of the person this login is for, or None.

    The login check and its limit both use this, so they always agree on who it is.
    """
    data = request.data if isinstance(request.data, dict) else {}
    if "user" not in data:
        return normalize_phone(str(data.get("phone", "")))

    tablet = tablet_for(request)
    if tablet is None:
        return None
    try:
        person = people_at(tablet.location).filter(pk=data["user"]).first()
    except (TypeError, ValueError, OverflowError):
        return None
    return person and str(person.phone)
