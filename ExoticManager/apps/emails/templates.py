"""An explicit set of text-only merge fields for operational correspondence."""

import re
from typing import Any

from django.core.exceptions import ValidationError

from apps.businesses.models import Business
from apps.document_templates.models import DocumentResource
from apps.document_templates.rendering import amount

FIELDS = {
    "business_name",
    "document_type",
    "reference",
    "party_name",
    "document_date",
    "due_date",
    "total",
    "currency_code",
}
TOKEN = re.compile(r"\{\{\s*([a-z][a-z0-9_]*)\s*\}\}")


def validate_template(value: str) -> None:
    remaining = TOKEN.sub("", value)
    if (
        "{{" in remaining
        or "}}" in remaining
        or any(match.group(1) not in FIELDS for match in TOKEN.finditer(value))
    ):
        raise ValidationError("Use únicamente los campos de combinación disponibles.")


def merge(value: str, context: dict[str, str]) -> str:
    validate_template(value)
    return TOKEN.sub(lambda match: context[match.group(1)], value)


def merge_context(business: Business, resource: str, document: Any) -> dict[str, str]:
    currency = getattr(getattr(document, "currency", None), "currency_id", "") or business.currency_code
    return {
        "business_name": business.name,
        "document_type": str(DocumentResource(resource).label),
        "reference": document.reference,
        "party_name": getattr(document, "party_name", ""),
        "document_date": str(getattr(document, "document_date", getattr(document, "entry_date", "")) or ""),
        "due_date": str(getattr(document, "due_date", "") or ""),
        "total": amount(getattr(document, "total", "")),
        "currency_code": str(currency),
    }
