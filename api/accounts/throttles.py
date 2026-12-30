from rest_framework.throttling import SimpleRateThrottle

from .utils import login_phone


class LoginPhoneThrottle(SimpleRateThrottle):
    """Limits tries per person, by phone or by name, wherever they come from."""

    scope = "login_phone"

    def get_cache_key(self, request, view):
        phone = login_phone(request)
        return phone and self.cache_format % {"scope": self.scope, "ident": phone}
