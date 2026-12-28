from datetime import date
from decimal import Decimal

from rest_framework.exceptions import ValidationError

from apps.businesses.models import Business
from apps.currencies.models import BusinessCurrency, Currency, ExchangeRate

CURRENCIES: dict[str, tuple[str, int]] = {
    "COP": ("Peso colombiano", 2),
    "USD": ("Dólar estadounidense", 2),
    "EUR": ("Euro", 2),
    "MXN": ("Peso mexicano", 2),
    "PEN": ("Sol peruano", 2),
    "CLP": ("Peso chileno", 0),
    "ARS": ("Peso argentino", 2),
    "BRL": ("Real brasileño", 2),
    "GBP": ("Libra esterlina", 2),
    "JPY": ("Yen japonés", 0),
    "CAD": ("Dólar canadiense", 2),
    "CHF": ("Franco suizo", 2),
    "BHD": ("Dinar bareiní", 3),
    "KWD": ("Dinar kuwaití", 3),
}


def ensure_currency_catalog() -> None:
    existing = set(Currency.objects.filter(code__in=CURRENCIES).values_list("code", flat=True))
    if len(existing) == len(CURRENCIES):
        return
    Currency.objects.bulk_create(
        [
            Currency(code=code, name=name, decimal_places=precision)
            for code, (name, precision) in CURRENCIES.items()
            if code not in existing
        ],
        ignore_conflicts=True,
    )


def ensure_base_currency(business: Business) -> BusinessCurrency:
    ensure_currency_catalog()
    member = BusinessCurrency.objects.select_related("currency").filter(
        business=business, currency_id=business.currency_code,
    ).first()
    if member is not None:
        return member
    name, places = CURRENCIES.get(business.currency_code, (business.currency_code, 2))
    currency, _ = Currency.objects.get_or_create(
        code=business.currency_code, defaults={"name": name, "decimal_places": places}
    )
    member, _ = BusinessCurrency.objects.get_or_create(business=business, currency=currency)
    return member


def effective_rate(currency: BusinessCurrency, day: date) -> tuple[Decimal, ExchangeRate | None]:
    if currency.is_base:
        return Decimal(1), None
    rate = (
        ExchangeRate.objects.filter(currency=currency, effective_date__lte=day)
        .order_by("-effective_date")
        .first()
    )
    if rate is None:
        raise ValidationError(f"No existe tasa de cambio para {currency.currency_id} al {day.isoformat()}.")
    return rate.rate_to_base, rate
