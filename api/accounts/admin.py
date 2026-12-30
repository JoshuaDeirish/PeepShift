from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from core.models import UserLocation

from .models import User


class UserLocationInline(admin.TabularInline):
    model = UserLocation
    extra = 0


@admin.register(User)
class CustomUserAdmin(UserAdmin):
    model = User
    inlines = [UserLocationInline]

    list_display = ("phone", "first_name", "last_name", "role", "is_staff", "is_active")
    list_filter = ("is_staff", "is_superuser", "is_active", "groups", "role")
    ordering = ("phone",)
    search_fields = ("phone", "first_name", "last_name")

    fieldsets = (
        (None, {"fields": ("phone", "password")}),
        ("Personal info", {"fields": ("first_name", "last_name", "email")}),
        (
            "Permissions",
            {
                "fields": (
                    "is_active",
                    "is_staff",
                    "is_superuser",
                    "groups",
                    "role",
                    "must_change_pin",
                    "user_permissions",
                ),
            },
        ),
        ("Important dates", {"fields": ("last_login", "date_joined")}),
    )

    add_fieldsets = (
        (
            None,
            {
                "classes": ("wide",),
                "fields": ("phone", "password1", "password2"),
            },
        ),
    )
