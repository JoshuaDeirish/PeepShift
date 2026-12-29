from django.contrib.auth import get_user_model
from django.db.models import OuterRef, Subquery
from rest_framework import serializers

from core.utils import business_date_for

from .models import (
    ChecklistRun,
    ChecklistTemplate,
    ItemCompletion,
    Station,
    TemplateItem,
    TemplateVersion,
)


class StationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Station
        fields = ("id", "name")


class TemplateItemSerializer(serializers.ModelSerializer):
    station = StationSerializer(read_only=True)

    class Meta:
        model = TemplateItem
        fields = ("id", "text", "order", "station")


class TemplateVersionSerializer(serializers.ModelSerializer):
    items = TemplateItemSerializer(many=True, read_only=True)
    is_published = serializers.ReadOnlyField()

    class Meta:
        model = TemplateVersion
        fields = (
            "id",
            "version_number",
            "published_at",
            "is_published",
            "items",
        )


class ChecklistTemplateSerializer(serializers.ModelSerializer):
    published_version = serializers.SerializerMethodField()

    class Meta:
        model = ChecklistTemplate
        fields = ("id", "name", "published_version")

    def get_published_version(self, obj):
        version = (
            obj.versions.filter(published_at__isnull=False)
            .order_by("-version_number")
            .first()
        )
        if version is None:
            return None
        return TemplateVersionSerializer(version).data


class ChecklistStartRunSerializer(serializers.Serializer):
    station_id = serializers.IntegerField()

    def save(self, station):
        """Return (run, created) for the station's current business date."""
        business_date = business_date_for(station.location)

        # Look up first: a version published mid-shift must not affect tonight's run.
        run = ChecklistRun.objects.filter(
            station=station, business_date=business_date
        ).first()
        if run is not None:
            return run, False

        latest_published = (
            TemplateVersion.objects.filter(
                template=OuterRef("template"), published_at__isnull=False
            )
            .order_by("-version_number")
            .values("pk")[:1]
        )
        version = (
            TemplateVersion.objects.filter(
                pk=Subquery(latest_published),
                template__location=station.location,
                template__is_active=True,
                items__station=station,
            )
            .order_by("-published_at")
            .first()
        )
        if version is None:
            raise serializers.ValidationError(
                {"station_id": "This station has no published checklist."}
            )

        return ChecklistRun.objects.get_or_create(
            station=station,
            business_date=business_date,
            defaults={"version": version},
        )


class UserNameSerializer(serializers.ModelSerializer):
    class Meta:
        model = get_user_model()
        fields = ("id", "first_name", "last_name")


class ItemCompletionSerializer(serializers.ModelSerializer):
    completed_by = UserNameSerializer(read_only=True)

    class Meta:
        model = ItemCompletion
        fields = ("id", "completed_by", "completed_at")


class RunItemSerializer(TemplateItemSerializer):
    """Needs context["completions"]: active completions keyed by item id."""

    completion = serializers.SerializerMethodField()

    class Meta(TemplateItemSerializer.Meta):
        fields = (*TemplateItemSerializer.Meta.fields, "completion")

    def get_completion(self, obj):
        completion = self.context["completions"].get(obj.pk)
        return completion and ItemCompletionSerializer(completion).data


class SignOffSerializer(serializers.ModelSerializer):
    class Meta:
        model = ChecklistRun
        fields = ("signoff_note",)

    def validate(self, attrs):
        run = self.instance
        checked = run.completions.filter(uncompleted_at__isnull=True).values("item_id")
        unchecked = run.version.items.filter(station=run.station).exclude(
            pk__in=checked
        )
        if not attrs.get("signoff_note") and unchecked.exists():
            raise serializers.ValidationError(
                {"signoff_note": "Add a note explaining why items are unchecked."}
            )
        return attrs


class ChecklistRunSerializer(serializers.ModelSerializer):
    station = StationSerializer(read_only=True)
    signed_off_by = UserNameSerializer(read_only=True)
    items = serializers.SerializerMethodField()

    class Meta:
        model = ChecklistRun
        fields = (
            "id",
            "station",
            "business_date",
            "signed_off_at",
            "signed_off_by",
            "signoff_note",
            "is_signed_off",
            "items",
        )

    def get_items(self, obj):
        items = obj.version.items.filter(station=obj.station).select_related("station")
        completions = {
            completion.item_id: completion
            for completion in obj.completions.filter(
                uncompleted_at__isnull=True
            ).select_related("completed_by")
        }
        return RunItemSerializer(
            items, many=True, context={"completions": completions}
        ).data
