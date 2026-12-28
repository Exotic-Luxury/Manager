import re

from django.db import IntegrityError
from rest_framework.exceptions import APIException, ValidationError
from rest_framework.request import Request


class VersionConflict(APIException):
    status_code = 412
    default_code = "version_conflict"
    default_detail = "El registro cambió. Actualice la información e inténtelo nuevamente."


class PreconditionRequired(APIException):
    status_code = 428
    default_code = "version_required"
    default_detail = "Envíe la versión del registro mediante If-Match."


class IntegrityConflict(APIException):
    status_code = 409
    default_code = "integrity_conflict"
    default_detail = "La operación incumple una restricción de integridad o el registro está en uso."


def expected_version(request: Request) -> int:
    value = request.headers.get("If-Match")
    if value is None:
        raise PreconditionRequired
    match = re.fullmatch(r'"([1-9][0-9]*)"', value)
    if not match or len(match.group(1)) > 10:
        raise ValidationError("Cabecera If-Match inválida.")
    return int(match.group(1))


def require_version(current: int, expected: int) -> None:
    if current != expected:
        raise VersionConflict


def translate_integrity_error(error: IntegrityError) -> IntegrityConflict:
    return IntegrityConflict()
