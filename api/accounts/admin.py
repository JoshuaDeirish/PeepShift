from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from django.contrib.auth.forms import AdminPasswordChangeForm
from django.core.exceptions import ValidationError
from django.forms.models import BaseInlineFormSet
from rest_framework.authtoken.models import Token

from core.admin import ReadOnlyAdminMixin
from core.models import UserLocation

from .models import Tablet, User


class SignOutOnPasswordChangeForm(AdminPasswordChangeForm):
    def save(self, commit=True):
        user = super().save(commit)
        Token.objects.filter(user=user).delete()
        return user


class OnePrimaryFormSet(BaseInlineFormSet):
    def clean(self):
        super().clean()
        kept = [
            form.cleaned_data
            for form in self.forms
            if hasattr(form, "cleaned_data") and not form.cleaned_data.get("DELETE")
        ]
        if sum(bool(data.get("is_primary")) for data in kept) > 1:
            raise ValidationError("Only one location can be the primary one.")


class UserLocationInline(admin.TabularInline):
    model = UserLocation
    formset = OnePrimaryFormSet
    extra = 0


@admin.register(User)
class CustomUserAdmin(UserAdmin):
    model = User
    inlines = [UserLocationInline]
    change_password_form = SignOutOnPasswordChangeForm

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
                "fields": (
                    "phone",
                    "first_name",
                    "last_name",
                    "role",
                    "password1",
                    "password2",
                ),
            },
        ),
    )

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        if "is_active" in form.changed_data:
            Token.objects.filter(user=obj).delete()


@admin.register(Tablet)
class TabletAdmin(ReadOnlyAdminMixin, admin.ModelAdmin):
    list_display = ("name", "location", "last_user", "created_at", "turned_off_at")
    list_filter = ("location",)
    list_select_related = ("location", "last_user")
    exclude = ("key_hash",)
