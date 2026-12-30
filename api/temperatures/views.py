from django.db import transaction
from django.db.models import Prefetch, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.decorators import action
from rest_framework.exceptions import APIException, PermissionDenied
from rest_framework.mixins import ListModelMixin
from rest_framework.response import Response
from rest_framework.viewsets import GenericViewSet

from accounts.permissions import SUPERVISOR_AND_ABOVE, IsManagerOrAdmin
from core.models import Location
from core.utils import business_date_for

from .models import Equipment, TemperatureReading
from .serializers import (
    CorrectionSerializer,
    EquipmentLimitsSerializer,
    EquipmentSerializer,
    ReadingNoteSerializer,
    TemperatureReadingSerializer,
)


class ReadingConflict(APIException):
    status_code = status.HTTP_409_CONFLICT
    default_code = "reading_conflict"


class EquipmentViewSet(ListModelMixin, GenericViewSet):
    serializer_class = EquipmentSerializer
    lookup_value_regex = "[0-9]+"

    def get_permissions(self):
        permissions = super().get_permissions()
        if self.action == "partial_update":
            permissions.append(IsManagerOrAdmin())
        return permissions

    def get_queryset(self):
        return Equipment.objects.filter(
            location__user_links__user=self.request.user, is_active=True
        )

    def filter_queryset(self, queryset):
        # Each location has its own timezone and cutoff, so its own "today".
        today = Q()
        for location in Location.objects.filter(user_links__user=self.request.user):
            today |= Q(location=location, business_date=business_date_for(location))
        readings = TemperatureReading.objects.filter(
            today, superseded_at__isnull=True
        ).select_related("equipment", "recorded_by")
        return queryset.prefetch_related(
            Prefetch("readings", queryset=readings, to_attr="todays_readings")
        )

    def partial_update(self, request, pk):
        equipment = get_object_or_404(self.get_queryset(), pk=pk)
        serializer = EquipmentLimitsSerializer(
            equipment, data=request.data, partial=True
        )
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)

    @action(methods=["post"], detail=True)
    @transaction.atomic
    def readings(self, request, pk):
        serializer = TemperatureReadingSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        # Locking the equipment means two people can't both log the same reading.
        equipment = get_object_or_404(
            self.get_queryset()
            .select_for_update(of=("self",))
            .select_related("location"),
            pk=pk,
        )
        if equipment.readings.filter(
            business_date=business_date_for(equipment.location),
            period=serializer.validated_data["period"],
            superseded_at__isnull=True,
        ).exists():
            raise ReadingConflict("This temperature has already been recorded.")
        serializer.save(equipment=equipment, recorded_by=request.user)
        return Response(serializer.data, status=status.HTTP_201_CREATED)


class TemperatureReadingViewSet(GenericViewSet):
    serializer_class = TemperatureReadingSerializer
    lookup_value_regex = "[0-9]+"

    @action(methods=["post"], detail=True)
    @transaction.atomic
    def correct(self, request, pk):
        reading = self.get_locked_reading(pk)
        if (
            reading.recorded_by_id != request.user.pk
            and request.user.role not in SUPERVISOR_AND_ABOVE
        ):
            raise PermissionDenied(
                "Only the person who took this reading or a supervisor can correct it."
            )
        serializer = CorrectionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        reading.superseded_at = timezone.now()
        reading.save(update_fields=["superseded_at"])
        serializer.save(
            equipment=reading.equipment,
            period=reading.period,
            recorded_by=request.user,
        )
        return Response(serializer.data, status=status.HTTP_201_CREATED)

    @action(methods=["post"], detail=True)
    @transaction.atomic
    def note(self, request, pk):
        reading = self.get_locked_reading(pk)
        if reading.recorded_by_id != request.user.pk:
            raise PermissionDenied("Only the person who took this reading can add a note.")
        if reading.corrective_action:
            raise ReadingConflict("This reading already has a note.")
        serializer = ReadingNoteSerializer(reading, data=request.data)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(self.get_serializer(reading).data)

    def get_locked_reading(self, pk):
        """Return today's current reading, holding its row lock."""
        reading = get_object_or_404(
            TemperatureReading.objects.select_for_update(of=("self",))
            .select_related("equipment__location", "recorded_by")
            .filter(location__user_links__user=self.request.user),
            pk=pk,
        )
        if reading.superseded_at is not None:
            raise ReadingConflict("This reading has already been corrected.")
        if reading.business_date != business_date_for(reading.equipment.location):
            raise ReadingConflict("This reading is from a past day and can't be changed.")
        return reading
