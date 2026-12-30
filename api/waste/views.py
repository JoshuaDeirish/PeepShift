from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.decorators import action
from rest_framework.exceptions import APIException, PermissionDenied
from rest_framework.mixins import CreateModelMixin, ListModelMixin
from rest_framework.response import Response
from rest_framework.viewsets import GenericViewSet

from accounts.permissions import SUPERVISOR_AND_ABOVE
from core.models import Location
from core.utils import business_date_for

from .models import WasteEntry, WasteItem
from .serializers import (
    WasteCorrectionSerializer,
    WasteEntrySerializer,
    WasteItemSerializer,
)


class WasteEntryLocked(APIException):
    status_code = status.HTTP_409_CONFLICT
    default_code = "waste_entry_locked"


class WasteItemViewSet(ListModelMixin, GenericViewSet):
    serializer_class = WasteItemSerializer

    def get_queryset(self):
        return WasteItem.objects.filter(
            location__user_links__user=self.request.user, is_active=True
        )


class WasteEntryViewSet(CreateModelMixin, ListModelMixin, GenericViewSet):
    serializer_class = WasteEntrySerializer
    lookup_value_regex = "[0-9]+"

    def get_queryset(self):
        return WasteEntry.objects.filter(
            location__user_links__user=self.request.user
        ).select_related("item__location", "recorded_by")

    def filter_queryset(self, queryset):
        # Each location has its own timezone and cutoff, so its own "tonight".
        tonight = Q()
        for location in Location.objects.filter(user_links__user=self.request.user):
            tonight |= Q(location=location, business_date=business_date_for(location))
        return queryset.filter(tonight, voided_at__isnull=True)

    def perform_create(self, serializer):
        serializer.save(recorded_by=self.request.user)

    @action(methods=["post"], detail=True)
    @transaction.atomic
    def correct(self, request, pk):
        entry = self.get_locked_entry(pk)
        serializer = WasteCorrectionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        self.void(entry)
        serializer.save(
            item=entry.item,
            unit=entry.unit,
            note=serializer.validated_data.get("note", entry.note),
            corrects=entry,
            recorded_by=request.user,
        )
        return Response(serializer.data, status=status.HTTP_201_CREATED)

    @action(methods=["post"], detail=True)
    @transaction.atomic
    def remove(self, request, pk):
        self.void(self.get_locked_entry(pk))
        return Response(status=status.HTTP_204_NO_CONTENT)

    def void(self, entry):
        entry.voided_by = self.request.user
        entry.voided_at = timezone.now()
        entry.save(update_fields=["voided_by", "voided_at"])

    def get_locked_entry(self, pk):
        """Return tonight's entry if this user may change it, holding its row lock."""
        entry = get_object_or_404(
            self.get_queryset().select_for_update(of=("self",)), pk=pk
        )
        if (
            entry.recorded_by_id != self.request.user.pk
            and self.request.user.role not in SUPERVISOR_AND_ABOVE
        ):
            raise PermissionDenied(
                "Only the person who logged this or a supervisor can change it."
            )
        if entry.voided_at is not None:
            raise WasteEntryLocked("This entry has already been corrected or removed.")
        if entry.business_date != business_date_for(entry.item.location):
            raise WasteEntryLocked("This entry is from a past day and can't be changed.")
        return entry
