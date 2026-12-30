from rest_framework.throttling import SimpleRateThrottle

from .utils import normalize_phone


class LoginPhoneThrottle(SimpleRateThrottle):
    """Limits tries per phone number, however it is typed and wherever they come from."""

    scope = "login_phone"

    def get_cache_key(self, request, view):
        data = request.data if isinstance(request.data, dict) else {}
        phone = normalize_phone(str(data.get("phone", "")))
        return phone and self.cache_format % {"scope": self.scope, "ident": phone}
