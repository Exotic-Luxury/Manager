from django.conf import settings
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import render
from django.views.csrf import csrf_failure as django_csrf_failure
from django.views.decorators.csrf import ensure_csrf_cookie

from apps.common.json_contract import validate_keys


def json_error(error_code: str, message: str, status: int) -> JsonResponse:
    data = {"error_code": error_code, "message": message, "errors": []}
    validate_keys(data)
    return JsonResponse(data, status=status)


def csrf_failure(request: HttpRequest, reason: str = "") -> HttpResponse:
    if request.path.startswith("/api/"):
        return json_error("csrf_failed", "La validación CSRF falló.", 403)
    return django_csrf_failure(request, reason)


def not_found(request: HttpRequest, exception: Exception) -> HttpResponse:
    if request.path.startswith("/api/"):
        return json_error("not_found", "Recurso no encontrado.", 404)
    return HttpResponse("Página no encontrada.", status=404)


def server_error(request: HttpRequest) -> HttpResponse:
    if request.path.startswith("/api/"):
        return json_error("server_error", "Error interno.", 500)
    return HttpResponse("Error interno.", status=500)


@ensure_csrf_cookie
def app_shell(request: HttpRequest) -> HttpResponse:
    response = render(request, "app_shell.html")
    if not settings.DJANGO_VITE["default"]["dev_mode"]:
        websocket = ("wss://" if request.is_secure() else "ws://") + request.get_host()
        response["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data: blob:; font-src 'self'; object-src 'none'; "
            "base-uri 'self'; form-action 'self'; frame-ancestors 'none'; "
            f"connect-src 'self' {websocket}"
        )
    if request.path.startswith("/portal/"):
        response["Referrer-Policy"] = "no-referrer"
    return response

