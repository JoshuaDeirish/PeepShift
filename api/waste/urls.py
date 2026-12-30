from rest_framework.routers import DefaultRouter

from .views import WasteEntryViewSet, WasteItemViewSet

router = DefaultRouter()
router.register("waste-items", WasteItemViewSet, basename="waste-item")
router.register("waste", WasteEntryViewSet, basename="waste")

urlpatterns = router.urls
