import secrets

from django.conf import settings
from django.http import HttpRequest, HttpResponse, JsonResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from apps.observability.metrics import database_ready, redis_ready


def live(request: HttpRequest) -> JsonResponse:
    return JsonResponse({"status": "ok"})


def ready(request: HttpRequest) -> JsonResponse:
    database = database_ready()
    redis = redis_ready()
    return JsonResponse(
        {
            "status": "ok" if database and redis else "unavailable",
            "database": "postgresql" if database else "unavailable",
            "redis": "ok" if redis else "unavailable",
        },
        status=200 if database and redis else 503,
    )


def metrics(request: HttpRequest) -> HttpResponse:
    authorization = request.headers.get("Authorization", "")
    token = settings.OBSERVABILITY_METRICS_TOKEN
    authenticated = request.user.is_authenticated and request.user.is_superuser
    if not authenticated and not (
        token and secrets.compare_digest(authorization.encode(), ("Bearer " + token).encode())
    ):
        return JsonResponse(
            {"error_code": "forbidden", "message": "Acceso restringido.", "errors": []}, status=403
        )
    return HttpResponse(generate_latest(), content_type=CONTENT_TYPE_LATEST)
