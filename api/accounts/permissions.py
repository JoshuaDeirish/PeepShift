from rest_framework.permissions import BasePermission

from .models import UserRole
from .utils import tablet_for

SUPERVISOR_AND_ABOVE = (UserRole.SUPERVISOR, UserRole.MANAGER, UserRole.ADMIN)


class PinIsCurrent(BasePermission):
    message = "You must change your PIN before continuing."

    def has_permission(self, request, view):
        user = request.user
        if not user or not user.is_authenticated:
            return False
        return not user.must_change_pin

class IsSupervisorOrAbove(BasePermission):
    def has_permission(self, request, view):
        user = request.user
        if not user or not user.is_authenticated:
            return False
        return user.role in SUPERVISOR_AND_ABOVE


class IsManagerOrAdmin(BasePermission):
    def has_permission(self, request, view):
        user = request.user
        if not user or not user.is_authenticated:
            return False
        return user.role in (UserRole.MANAGER, UserRole.ADMIN)


class HasTabletKey(BasePermission):
    message = "This tablet is not set up."

    def has_permission(self, request, view):
        request.tablet = tablet_for(request)
        return request.tablet is not None
