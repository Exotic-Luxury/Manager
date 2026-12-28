import logging
import re
from collections.abc import Callable
from time import perf_counter
from uuid import uuid4

from django.http import HttpRequest, HttpResponse

from apps.observability.logging import request_id_var
from apps.observability.metrics import IN_PROGRESS, LATENCY, REQUESTS

logger = logging.getLogger(__name__)
REQUEST_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"}


class RequestTelemetryMiddleware:
    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        incoming = request.headers.get("X-Request-ID", "")
        request_id = incoming if REQUEST_ID.fullmatch(incoming) else str(uuid4())
        context = request_id_var.set(request_id)
        started = perf_counter()
        IN_PROGRESS.inc()
        response = None
        try:
            response = self.get_response(request)
            response["X-Request-ID"] = request_id
            return response
        finally:
            duration = perf_counter() - started
            IN_PROGRESS.dec()
            method = request.method if request.method in METHODS else "OTHER"
            route = (
                request.resolver_match.route
                if request.resolver_match and request.resolver_match.route
                else "unmatched"
            )
            code = response.status_code if response is not None else 500
            REQUESTS.labels(method, route, str(code)).inc()
            LATENCY.labels(method, route).observe(duration)
            if request.path.startswith("/api/") or code >= 400:
                logger.info(
                    "Solicitud HTTP",
                    extra={
                        "request_id": request_id,
                        "method": method,
                        "route": route,
                        "status_code": code,
                        "duration_ms": round(duration * 1000, 2),
                    },
                )
            request_id_var.reset(context)
