from rest_framework.routers import DefaultRouter

from .views import EquipmentViewSet, TemperatureReadingViewSet

router = DefaultRouter()
router.register("equipment", EquipmentViewSet, basename="equipment")
router.register("readings", TemperatureReadingViewSet, basename="reading")

urlpatterns = router.urls
