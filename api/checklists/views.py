from django.db import transaction
from django.db.models import Prefetch
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.decorators import action
from rest_framework.exceptions import APIException, PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.viewsets import GenericViewSet, ReadOnlyModelViewSet

from accounts.permissions import (
    SUPERVISOR_AND_ABOVE,
    IsSupervisorOrAbove,
    PinIsCurrent,
)

from .models import (
    ChecklistRun,
    ChecklistTemplate,
    Station,
    latest_published_versions,
)
from .serializers import (
    ChecklistRunSerializer,
    ChecklistStartRunSerializer,
    ChecklistTemplateSerializer,
    RunItemSerializer,
    SignOffSerializer,
)


class RunLocked(APIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = "This checklist is closed and can no longer be changed."
    default_code = "run_locked"


class ChecklistTemplateViewSet(ReadOnlyModelViewSet):
    serializer_class = ChecklistTemplateSerializer

    def get_queryset(self):
        location_ids = self.request.user.location_links.values_list(
            "location_id", flat=True
        )
        return (
            ChecklistTemplate.objects.filter(
                location_id__in=location_ids, is_active=True
            )
            .prefetch_related(
                Prefetch(
                    "versions",
                    queryset=latest_published_versions().prefetch_related(
                        "items__station"
                    ),
                    to_attr="published_versions",
                )
            )
        )


class ChecklistRunViewSet(GenericViewSet):
    serializer_class = ChecklistRunSerializer
    lookup_value_regex = "[0-9]+"

    @action(methods=["post"], detail=False)
    def start(self, request):
        input_serializer = ChecklistStartRunSerializer(data=request.data)
        input_serializer.is_valid(raise_exception=True)

        location_ids = request.user.location_links.values_list(
            "location_id", flat=True
        )
        station = get_object_or_404(
            Station.objects.select_related("location"),
            id=input_serializer.validated_data["station_id"],
            location_id__in=location_ids,
            is_active=True,
        )

        run, created = input_serializer.save(station=station)
        return Response(
            self.get_serializer(run).data,
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )

    @action(
        methods=["post"], detail=True, url_path=r"items/(?P<item_id>[0-9]+)/complete"
    )
    @transaction.atomic
    def complete(self, request, pk, item_id):
        run, item, completion = self.get_locked_item(pk, item_id)
        created = completion is None
        if created:
            completion = run.completions.create(item=item, completed_by=request.user)
        return self.item_response(
            item,
            completion,
            status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )

    @action(
        methods=["post"], detail=True, url_path=r"items/(?P<item_id>[0-9]+)/uncomplete"
    )
    @transaction.atomic
    def uncomplete(self, request, pk, item_id):
        _, item, completion = self.get_locked_item(pk, item_id)
        if completion is not None:
            if (
                completion.completed_by_id != request.user.pk
                and request.user.role not in SUPERVISOR_AND_ABOVE
            ):
                raise PermissionDenied(
                    "Only the person who checked this item or a supervisor can uncheck it."
                )
            completion.uncompleted_by = request.user
            completion.uncompleted_at = timezone.now()
            completion.save(update_fields=["uncompleted_by", "uncompleted_at"])
        return self.item_response(item, None, status.HTTP_200_OK)

    @action(
        methods=["post"],
        detail=True,
        url_path="sign-off",
        permission_classes=[IsAuthenticated, PinIsCurrent, IsSupervisorOrAbove],
    )
    @transaction.atomic
    def sign_off(self, request, pk):
        run = self.get_locked_run(pk)
        if not run.is_open:
            raise RunLocked()
        serializer = SignOffSerializer(run, data=request.data)
        serializer.is_valid(raise_exception=True)
        serializer.save(signed_off_by=request.user, signed_off_at=timezone.now())
        return Response(self.get_serializer(run).data)

    def get_locked_run(self, pk):
        """Hold the run's row lock so checks and sign-off can't interleave."""
        location_ids = self.request.user.location_links.values_list(
            "location_id", flat=True
        )
        return get_object_or_404(
            ChecklistRun.objects.select_for_update(of=("self",))
            .select_related("version", "station__location")
            .filter(station__location_id__in=location_ids),
            pk=pk,
        )

    def get_locked_item(self, pk, item_id):
        """Return (run, item, active completion), holding the run's row lock."""
        run = self.get_locked_run(pk)
        item = get_object_or_404(
            run.version.items.select_related("station"),
            pk=item_id,
            station=run.station,
        )
        if not run.is_open:
            raise RunLocked()
        completion = (
            run.completions.filter(item=item, uncompleted_at__isnull=True)
            .select_related("completed_by")
            .first()
        )
        return run, item, completion

    def item_response(self, item, completion, status_code):
        serializer = RunItemSerializer(
            item, context={"completions": {item.pk: completion}}
        )
        return Response(serializer.data, status=status_code)
