from django.contrib import admin
from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView


admin.site.has_permission = lambda request: request.user.is_active and request.user.is_superuser


def health(request):
    """For the deploy and the proxy: the app is up and can reach its database. Says nothing else."""
    from django.db import connection
    from django.http import JsonResponse
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
    except Exception:
        return JsonResponse({"ok": False}, status=503)
    return JsonResponse({"ok": True})


from apps.cyber.media import ArrivingView, HelperView, NextView, ProgressView

urlpatterns = [
    # A program fetched from a terminal, which is not signed in; it holds nothing private.
    path("api/programs/dukaflow-downloads.py", HelperView.as_view()),
    # What that program asks and sends when it downloads for other devices; it proves itself with its own key.
    path("api/programs/downloads/next/", NextView.as_view()),
    path("api/programs/downloads/<uuid:job>/", ProgressView.as_view()),
    path("api/programs/downloads/<uuid:job>/files/<int:number>/", ArrivingView.as_view()),
    path("healthz", health),
    path("platform-admin/", admin.site.urls),
    path("api/v1/", include("api.urls")),
    path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
    path("api/docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="swagger-ui"),
]

from apps.tenancy.media import private_media
from apps.commerce.receipts import forward_receipt_link
urlpatterns += [path("media/<path:path>", private_media), path("r/<str:token>", forward_receipt_link)]
