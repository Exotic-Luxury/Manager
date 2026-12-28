from rest_framework.exceptions import ValidationError
from rest_framework.request import Request


def validate_query(request: Request, allowed: set[str]) -> None:
    extras = set(request.query_params) - allowed
    if extras:
        raise ValidationError({name: "Parámetro no permitido." for name in sorted(extras)})
    for key in request.query_params:
        if len(request.query_params.getlist(key)) != 1:
            raise ValidationError({key: "El parámetro debe aparecer una sola vez."})


def exact_value(request: Request, field: str) -> str:
    value = request.query_params[field]
    if not value.strip() or len(value) > 255:
        raise ValidationError({field: "El identificador debe contener entre 1 y 255 caracteres."})
    return value
