from rest_framework.routers import DefaultRouter

from .views import ChecklistRunViewSet, ChecklistTemplateViewSet

router = DefaultRouter()
router.register("templates", ChecklistTemplateViewSet, basename="template")
router.register("runs", ChecklistRunViewSet, basename="run")

urlpatterns = router.urls
