import json
import logging
import math
import re
from collections.abc import Mapping
from typing import Any, NoReturn

from django.conf import settings
from rest_framework import serializers
from rest_framework.exceptions import APIException, ParseError
from rest_framework.parsers import JSONParser
from rest_framework.renderers import JSONRenderer

KEY_PATTERN = re.compile(r"^[a-z][a-z0-9]*(?:_[a-z0-9]+)*$")
logger = logging.getLogger(__name__)


def validate_keys(value: Any) -> None:
    if isinstance(value, Mapping):
        for key, child in value.items():
            if not isinstance(key, str) or not KEY_PATTERN.fullmatch(key):
                raise ValueError(f"Clave JSON inválida: {key!r}")
            validate_keys(child)
    elif isinstance(value, (list, tuple)):
        for child in value:
            validate_keys(child)


def unique_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Clave JSON duplicada: {key!r}")
        result[key] = value
    return result


def invalid_constant(value: str) -> NoReturn:
    raise ValueError(f"Constante JSON inválida: {value}")


class PayloadTooLarge(APIException):
    status_code = 413
    default_detail = "El cuerpo de la solicitud excede el límite permitido."
    default_code = "payload_too_large"


def finite_float(value: str) -> float:
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("El valor JSON debe ser finito.")
    return number


class StrictJSONParser(JSONParser):
    def parse(
        self, stream: Any, media_type: str | None = None, parser_context: Mapping[str, Any] | None = None
    ) -> Any:
        try:
            limit = settings.DATA_UPLOAD_MAX_MEMORY_SIZE
            raw = stream.read(limit + 1)
            if len(raw) > limit:
                raise PayloadTooLarge
            data = json.loads(
                raw, object_pairs_hook=unique_pairs, parse_constant=invalid_constant, parse_float=finite_float
            )
            validate_keys(data)
            return data
        except (ValueError, UnicodeError, RecursionError) as exc:
            raise ParseError(str(exc)) from exc


def reject_unknown_fields(serializer: serializers.Serializer, data: Any) -> None:
    if not isinstance(data, Mapping):
        return
    writable = {name for name, field in serializer.fields.items() if not field.read_only}
    extras = set(data) - writable
    if extras:
        raise serializers.ValidationError({name: "Campo no permitido." for name in sorted(extras)})


class StrictModelSerializer(serializers.ModelSerializer):
    def to_internal_value(self, data: Any) -> Any:
        reject_unknown_fields(self, data)
        return super().to_internal_value(data)


class StrictSerializer(serializers.Serializer):
    def to_internal_value(self, data: Any) -> Any:
        reject_unknown_fields(self, data)
        return super().to_internal_value(data)


class StrictJSONRenderer(JSONRenderer):
    def render(
        self,
        data: Any,
        accepted_media_type: str | None = None,
        renderer_context: Mapping[str, Any] | None = None,
    ) -> bytes:
        try:
            validate_keys(data)
        except ValueError:
            logger.exception("Respuesta JSON incompatible")
            if renderer_context and renderer_context.get("response") is not None:
                renderer_context["response"].status_code = 500
            data = {"error_code": "invalid_response", "message": "Error interno.", "errors": []}
        return super().render(data, accepted_media_type, renderer_context)


def flatten_errors(data: Any, field: str = "") -> list[dict[str, str]]:
    if isinstance(data, Mapping):
        return [
            error
            for key, child in data.items()
            for error in flatten_errors(child, f"{field}.{key}" if field else str(key))
        ]
    if isinstance(data, list):
        return [
            error
            for index, child in enumerate(data)
            for error in flatten_errors(
                child, f"{field}[{index}]" if isinstance(child, (dict, list)) else field
            )
        ]
    return [{"field": field or "detail", "code": str(getattr(data, "code", "invalid")), "message": str(data)}]


def api_exception_handler(exc: Exception, context: dict[str, Any]) -> Any:
    from django.core.exceptions import RequestDataTooBig
    from django.db import IntegrityError
    from rest_framework.views import exception_handler

    from apps.common.concurrency import translate_integrity_error

    if isinstance(exc, IntegrityError):
        exc = translate_integrity_error(exc)
    elif isinstance(exc, RequestDataTooBig):
        exc = PayloadTooLarge()
    response = exception_handler(exc, context)
    if response is not None:
        details = flatten_errors(response.data)
        error_code = getattr(exc, "default_code", "request_error")
        message = details[0]["message"] if len(details) == 1 else "Revise los campos de la solicitud."
        response.data = {"error_code": str(error_code), "message": message, "errors": details}
    return response
