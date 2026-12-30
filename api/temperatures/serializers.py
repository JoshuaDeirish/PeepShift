from rest_framework import serializers

from accounts.serializers import UserNameSerializer
from core.utils import business_date_for

from .models import Equipment, ReadingPeriod, TemperatureReading


class TemperatureReadingSerializer(serializers.ModelSerializer):
    """Creating needs save(equipment=..., recorded_by=...)."""

    recorded_by = UserNameSerializer(read_only=True)
    alert = serializers.SerializerMethodField()

    class Meta:
        model = TemperatureReading
        fields = (
            "id",
            "period",
            "temperature",
            "is_out_of_range",
            "alert",
            "corrective_action",
            "recorded_by",
            "recorded_at",
        )
        read_only_fields = ("is_out_of_range", "recorded_at")

    def get_alert(self, obj):
        if not obj.is_out_of_range:
            return None
        return (
            f"{obj.equipment.name} is not at the right temperature. Move all product "
            "into a working fridge or freezer and let a manager know."
        )

    def create(self, validated_data):
        equipment = validated_data["equipment"]
        return TemperatureReading.objects.create(
            **validated_data,
            location=equipment.location,
            business_date=business_date_for(equipment.location),
            is_out_of_range=equipment.is_out_of_range(validated_data["temperature"]),
        )


class CorrectionSerializer(TemperatureReadingSerializer):
    """The period comes from the reading being corrected."""

    class Meta(TemperatureReadingSerializer.Meta):
        read_only_fields = (
            *TemperatureReadingSerializer.Meta.read_only_fields,
            "period",
        )


class ReadingNoteSerializer(serializers.ModelSerializer):
    class Meta:
        model = TemperatureReading
        fields = ("corrective_action",)
        extra_kwargs = {"corrective_action": {"required": True, "allow_blank": False}}


class EquipmentSerializer(serializers.ModelSerializer):
    """Needs `todays_readings` prefetched: current readings for the business date."""

    readings = serializers.SerializerMethodField()

    class Meta:
        model = Equipment
        fields = ("id", "name", "type", "location", "min_temp", "max_temp", "readings")

    def get_readings(self, obj):
        by_period = {reading.period: reading for reading in obj.todays_readings}
        return {
            period: TemperatureReadingSerializer(by_period[period]).data
            if period in by_period
            else None
            for period in ReadingPeriod.values
        }


class EquipmentLimitsSerializer(serializers.ModelSerializer):
    class Meta:
        model = Equipment
        fields = ("id", "min_temp", "max_temp")

    def validate(self, attrs):
        min_temp = attrs.get("min_temp", self.instance.min_temp)
        max_temp = attrs.get("max_temp", self.instance.max_temp)
        if min_temp > max_temp:
            raise serializers.ValidationError(
                {"max_temp": "The highest temperature can't be below the lowest."}
            )
        return attrs
