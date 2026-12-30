from rest_framework import serializers
from django.contrib.auth import authenticate
from django.contrib.auth import get_user_model
from django.db import transaction
from core.models import Location, UserLocation
from .models import Tablet, UserRole
from .utils import generate_initial_pin, login_phone, normalize_phone

User = get_user_model()


def pin_spellings(pin):
    """Starting PINs contain capital initials, which people type in lowercase."""
    return dict.fromkeys((pin, pin.upper()))


class LoginSerializer(serializers.Serializer):
      """Sign in with a phone number, or with a name picked on a shared tablet."""

      phone = serializers.CharField(required=False)
      pin = serializers.CharField(write_only=True)

      default_error_messages = {
            "invalid_credentials": "Invalid phone number or pin.",
            "wrong_pin": "That PIN is not right.",
      }

      def validate(self, attrs):
        request = self.context["request"]
        error = "wrong_pin" if "user" in request.data else "invalid_credentials"
        phone = login_phone(request)
        if phone is None:
            self.fail(error)

        for pin in pin_spellings(attrs["pin"]):
            user = authenticate(
                request=request,
                username=phone,
                password=pin,
            )
            if user is not None:
                break
        else:
            self.fail(error)

        attrs["user"] = user
        return attrs

class ChangePinSerializer(serializers.Serializer):
    current_pin = serializers.CharField(write_only=True)
    new_pin = serializers.CharField(write_only=True)

    WEAK_PINS = {"000000", "111111", "123456", "654321", "121212"}

    def validate_current_pin(self, value):
        user = self.context["request"].user
        if not any(user.check_password(pin) for pin in pin_spellings(value)):
            raise serializers.ValidationError("Current PIN is incorrect.")
        return value

    def validate_new_pin(self, value):
        if len(value) != 6:
            raise serializers.ValidationError("PIN must be exactly 6 digits.")
        if not value.isdigit():
            raise serializers.ValidationError("PIN must contain only numbers.")
        if value in self.WEAK_PINS:
            raise serializers.ValidationError("That PIN is too easy to guess.")
        if len(set(value)) == 1:
            raise serializers.ValidationError("PIN cannot be all the same digit.")

        user = self.context["request"].user
        if str(user.phone).endswith(value[-4:]):
            raise serializers.ValidationError(
                "PIN cannot contain the last 4 digits of your phone number."
            )
        return value

    def validate(self, attrs):
        if attrs["current_pin"] == attrs["new_pin"]:
            raise serializers.ValidationError(
                {"new_pin": "New PIN must be different from your current PIN."}
            )
        return attrs

    def save(self):
        user = self.context["request"].user
        user.set_password(self.validated_data["new_pin"])
        user.must_change_pin = False
        user.save(update_fields=["password", "must_change_pin"])
        return user

class UserNameSerializer(serializers.ModelSerializer):
    """How a person is shown to coworkers: never their phone number."""

    class Meta:
        model = User
        fields = ("id", "first_name", "last_name")


class UserSerializer(serializers.ModelSerializer):
    phone = serializers.CharField()
    locations = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = (
            "id",
            "phone",
            "first_name",
            "last_name",
            "role",
            "is_active",
            "must_change_pin",
            "locations",
        )

    def get_locations(self, obj):
        return [
            {
                "id": link.location_id,
                "name": link.location.name,
                "is_primary": link.is_primary,
            }
            for link in obj.location_links.select_related("location")
        ]

class OwnLocationField(serializers.PrimaryKeyRelatedField):
    """Only the creator's own locations can be chosen."""

    def get_queryset(self):
        return Location.objects.filter(user_links__user=self.context["request"].user)


class DefaultsToOnlyLocation:
    """`location` can be left out by someone who has just one."""

    def validate(self, attrs):
        if "location" not in attrs:
            locations = list(self.fields["location"].get_queryset()[:2])
            if not locations:
                raise serializers.ValidationError("You are not assigned to a location.")
            if len(locations) > 1:
                raise serializers.ValidationError({"location": "Choose a location."})
            attrs["location"] = locations[0]
        return attrs


class UserCreateSerializer(DefaultsToOnlyLocation, serializers.ModelSerializer):
    phone = serializers.CharField()
    initial_pin = serializers.CharField(read_only=True)
    location = OwnLocationField(write_only=True, required=False)

    class Meta:
        model = User
        fields = (
            "id",
            "phone",
            "first_name",
            "last_name",
            "initial_pin",
            "role",
            "location",
        )

    def validate_phone(self, value):
        normalized = normalize_phone(value)
        if normalized is None:
            raise serializers.ValidationError("Enter a valid phone number.")

        if User.objects.filter(phone=normalized).exists():
            raise serializers.ValidationError(
                "A user with that phone number already exists."
            )
        return normalized

    def validate_role(self, value):
        creator = self.context["request"].user

        if creator.role == UserRole.ADMIN:
            return value

        if value in (UserRole.MANAGER, UserRole.ADMIN):
            raise serializers.ValidationError(
                "You cannot create a user with that role."
            )
        return value

    @transaction.atomic
    def create(self, validated_data):
        pin = generate_initial_pin(
            validated_data["first_name"],
            validated_data["last_name"],
            validated_data["phone"],
        )

        user = User.objects.create_user(
            phone=validated_data["phone"],
            password=pin,
            first_name=validated_data["first_name"],
            last_name=validated_data["last_name"],
            role=validated_data.get("role", UserRole.STAFF),
            must_change_pin=True,
        )

        UserLocation.objects.create(
            user=user, location=validated_data["location"], is_primary=True
        )

        user.initial_pin = pin
        return user


class TabletSerializer(DefaultsToOnlyLocation, serializers.ModelSerializer):
    location = OwnLocationField(write_only=True, required=False)
    location_name = serializers.CharField(source="location.name", read_only=True)
    set_up_by = UserNameSerializer(read_only=True)

    class Meta:
        model = Tablet
        fields = ("id", "name", "location", "location_name", "set_up_by", "created_at")

    def create(self, validated_data):
        key = Tablet.new_key()
        user = self.context["request"].user
        tablet = Tablet.objects.create(
            **validated_data, key_hash=Tablet.hash_key(key), set_up_by=user, last_user=user
        )
        tablet.key = key
        return tablet
