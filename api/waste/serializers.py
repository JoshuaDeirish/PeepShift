from decimal import Decimal

from rest_framework import serializers

from accounts.serializers import UserNameSerializer
from core.utils import business_date_for

from .models import WasteEntry, WasteItem


class WasteItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = WasteItem
        fields = ("id", "name", "unit", "location")


class OwnItemField(serializers.PrimaryKeyRelatedField):
    """Only active items at the user's own locations exist as far as they can tell."""

    def get_queryset(self):
        return WasteItem.objects.filter(
            location__user_links__user=self.context["request"].user, is_active=True
        ).select_related("location")


class WasteEntrySerializer(serializers.ModelSerializer):
    """Creating needs save(recorded_by=...)."""

    item = OwnItemField()
    item_name = serializers.CharField(source="item.name", read_only=True)
    recorded_by = UserNameSerializer(read_only=True)

    class Meta:
        model = WasteEntry
        fields = (
            "id",
            "item",
            "item_name",
            "quantity",
            "unit",
            "note",
            "location",
            "recorded_by",
            "recorded_at",
        )
        read_only_fields = ("unit", "location", "recorded_at")
        extra_kwargs = {"quantity": {"min_value": Decimal("0.01")}}

    def create(self, validated_data):
        item = validated_data["item"]
        return WasteEntry.objects.create(
            **{"unit": item.unit, **validated_data},
            location=item.location,
            business_date=business_date_for(item.location),
        )


class WasteCorrectionSerializer(WasteEntrySerializer):
    """The item and unit come from the entry being corrected."""

    item = serializers.PrimaryKeyRelatedField(read_only=True)
