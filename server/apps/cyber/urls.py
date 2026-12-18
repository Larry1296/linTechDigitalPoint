from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .workers import pay_worker, worker, workers
from .income import charge_visit, delete_service, record_visit, add_group, add_option, edit_option, income_by_service, service_income, service_settings
from . import protectors
from .api import CyberJobViewSet, CyberServiceViewSet, MaterialRequirementViewSet, analysis_view, dashboard, public_services

router = DefaultRouter()
router.register("services", CyberServiceViewSet)
router.register("jobs", CyberJobViewSet)
router.register("materials", MaterialRequirementViewSet)

urlpatterns = [path("dashboard/", dashboard), path("analysis/", analysis_view), path("income/", income_by_service), path("income/groups/", add_group), path("income/record/", record_visit), path("income/checkout/", charge_visit), path("income/<int:pk>/settings/", service_settings), path("income/<int:pk>/delete/", delete_service), path("income/<int:pk>/", service_income), path("income/<int:pk>/options/", add_option), path("income/options/<int:pk>/", edit_option), path("public/services/", public_services), path("workers/", workers), path("workers/<int:pk>/", worker), path("workers/<int:pk>/pay/", pay_worker), path("", include(router.urls)),
    path("protectors/", protectors.protector_list), path("protectors/search/", protectors.search), path("protectors/import/", protectors.import_view),
    path("protectors/changes/", protectors.changes), path("protectors/changes/<int:pk>/undo/", protectors.undo),
    path("protectors/<int:pk>/", protectors.detail), path("protectors/<int:pk>/fit/", protectors.fit), path("protectors/<int:pk>/damaged/", protectors.damaged),
    path("protectors/<int:pk>/phones/<int:phone>/", protectors.remove_phone)]
