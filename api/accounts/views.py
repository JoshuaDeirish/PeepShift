from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import PermissionDenied
from rest_framework.authtoken.models import Token
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView
from rest_framework.generics import CreateAPIView, ListAPIView, ListCreateAPIView, get_object_or_404
from .models import Tablet, UserRole
from .permissions import HasTabletKey, IsManagerOrAdmin, PinIsCurrent
from .serializers import TabletSerializer, UserCreateSerializer, UserNameSerializer
from .throttles import LoginPhoneThrottle
from .utils import generate_initial_pin, people_at, tablet_for
from .serializers import ChangePinSerializer, LoginSerializer, UserSerializer

User = get_user_model()


def users_sharing_a_location_with(actor):
    location_ids = actor.location_links.values_list("location_id", flat=True)
    return User.objects.filter(
        location_links__location_id__in=location_ids
    ).distinct()


def get_manageable_user(actor, pk):
    user = get_object_or_404(users_sharing_a_location_with(actor), pk=pk)
    if actor.role != UserRole.ADMIN and user.role in (
        UserRole.MANAGER,
        UserRole.ADMIN,
    ):
        raise PermissionDenied("Only an admin can manage managers and admins.")
    return user


class LoginView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle, LoginPhoneThrottle]
    throttle_scope = "login"

    def post(self, request):
        by_name = isinstance(request.data, dict) and "user" in request.data
        tablet = tablet_for(request) if by_name else None
        if by_name and tablet is None:
            raise PermissionDenied(HasTabletKey.message)

        serializer = LoginSerializer(
            data=request.data, context={"request": request}
        )
        serializer.is_valid(raise_exception=True)

        user = serializer.validated_data["user"]
        with transaction.atomic():
            if by_name:
                # Locked so a tablet being turned off can't hand out one last login.
                tablet = get_object_or_404(
                    Tablet.objects.select_for_update(), pk=tablet.pk
                )
                if tablet.turned_off_at:
                    raise PermissionDenied(HasTabletKey.message)
                tablet.last_user = user
                tablet.save(update_fields=["last_user"])
            token, _ = Token.objects.get_or_create(user=user)

        return Response(
            {
                "token": token.key,
                "user": UserSerializer(user).data,
            },
            status=status.HTTP_200_OK,
        )


class LogoutView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        Token.objects.filter(user=request.user).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)

class ChangePinView(APIView):
    permission_classes = [IsAuthenticated]
    def post(self, request):
        serializer = ChangePinSerializer(
            data=request.data, context={"request": request}
        )
        serializer.is_valid(raise_exception=True)
        user = serializer.save()

        Token.objects.filter(user=user).delete()
        token = Token.objects.create(user=user)

        return Response(
            {"token": token.key, "user": UserSerializer(user).data},
            status=status.HTTP_200_OK,
        )


class MeView(APIView):
    permission_classes = [IsAuthenticated]
    def get(self, request):
        return Response(UserSerializer(request.user).data)



class UserCreateView(CreateAPIView):
    serializer_class = UserCreateSerializer
    permission_classes = [IsAuthenticated, PinIsCurrent, IsManagerOrAdmin]


class UserListView(ListAPIView):
    serializer_class = UserSerializer
    permission_classes = [IsAuthenticated, PinIsCurrent, IsManagerOrAdmin]

    def get_queryset(self):
        return users_sharing_a_location_with(self.request.user).prefetch_related(
            "location_links__location"
        )


class UserDeactivateView(APIView):
    permission_classes = [IsAuthenticated, PinIsCurrent, IsManagerOrAdmin]

    def post(self, request, pk):
        if pk == request.user.pk:
            return Response(
                {"detail": "You cannot deactivate yourself."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        user = get_manageable_user(request.user, pk)
        user.is_active = False
        user.save(update_fields=["is_active"])
        Token.objects.filter(user=user).delete()

        return Response(status=status.HTTP_204_NO_CONTENT)


class UserResetPinView(APIView):
    permission_classes = [IsAuthenticated, PinIsCurrent, IsManagerOrAdmin]

    def post(self, request, pk):
        user = get_manageable_user(request.user, pk)

        pin = generate_initial_pin(user.first_name, user.last_name, user.phone)
        user.set_password(pin)
        user.must_change_pin = True
        user.save(update_fields=["password", "must_change_pin"])
        Token.objects.filter(user=user).delete()

        return Response({"initial_pin": pin}, status=status.HTTP_200_OK)


class TabletListCreateView(ListCreateAPIView):
    serializer_class = TabletSerializer
    permission_classes = [IsAuthenticated, PinIsCurrent, IsManagerOrAdmin]

    def get_queryset(self):
        return Tablet.objects.filter(
            turned_off_at=None, location__user_links__user=self.request.user
        ).select_related("location", "set_up_by")

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        tablet = serializer.save()
        # The only time the key is ever shown.
        return Response(
            {**serializer.data, "key": tablet.key}, status=status.HTTP_201_CREATED
        )


class TabletTurnOffView(APIView):
    permission_classes = [IsAuthenticated, PinIsCurrent, IsManagerOrAdmin]

    @transaction.atomic
    def post(self, request, pk):
        tablet = get_object_or_404(
            Tablet.objects.select_for_update(of=("self",)).filter(
                location__user_links__user=request.user
            ),
            pk=pk,
        )
        if tablet.turned_off_at is None:
            tablet.turned_off_at = timezone.now()
            tablet.turned_off_by = request.user
            tablet.save(update_fields=["turned_off_at", "turned_off_by"])
            Token.objects.filter(user_id=tablet.last_user_id).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class TabletPeopleView(APIView):
    """The names to pick from on a shared tablet. The tablet's key is the login."""

    authentication_classes = []
    permission_classes = [HasTabletKey]

    def get(self, request):
        location = request.tablet.location
        return Response(
            {
                "location": location.name,
                "people": UserNameSerializer(people_at(location), many=True).data,
            }
        )
