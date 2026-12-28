from datetime import date
from decimal import Decimal, localcontext
from typing import Any

from django.db import transaction
from rest_framework.exceptions import ValidationError

from apps.audit.services import model_snapshot, record_change
from apps.businesses.access import lock_business
from apps.businesses.models import Business
from apps.common.catalog import validate_instance
from apps.common.money import checked_amount, quantize_amount
from apps.currencies.models import BusinessCurrency
from apps.ledger.models import AccountRole
from apps.ledger.services import check_historical_date
from apps.taxes.models import TaxCode, TaxComponent, TaxMode, TaxRate
from apps.users.models import User


@transaction.atomic
def publish_rate(
    *,
    business: Business,
    actor: User,
    tax_code: TaxCode,
    effective_date: date,
    mode: str,
    reverse_charge: bool,
    components: list[dict[str, Any]],
) -> TaxRate:
    business = lock_business(actor, business, "taxes")
    tax_code = TaxCode.objects.get(pk=tax_code.pk, business=business)
    if not tax_code.is_active:
        raise ValidationError("El código de impuesto está inactivo.")
    check_historical_date(business, effective_date)
    if mode == TaxMode.ZERO:
        if components or reverse_charge:
            raise ValidationError("Un impuesto exento no tiene componentes.")
    elif mode == TaxMode.TOTAL:
        if len(components) != 1 or components[0]["percentage"] != Decimal(100) or reverse_charge:
            raise ValidationError("El impuesto íntegro requiere un componente de 100%.")
    elif mode == TaxMode.STANDARD:
        if (
            not components
            or sum((c["percentage"] for c in components if c["percentage"] < 0), Decimal(0)) < -100
        ):
            raise ValidationError("Defina componentes válidos con retenciones acumuladas hasta 100%.")
    else:
        raise ValidationError("Modalidad tributaria inválida.")
    rate = TaxRate(
        business=business,
        tax_code=tax_code,
        effective_date=effective_date,
        mode=mode,
        reverse_charge=reverse_charge,
    )
    validate_instance(rate)
    rate.save()
    for position, data in enumerate(components, 1):
        account = data.get("account")
        if account is not None and (account.role != AccountRole.TAX or not account.is_active):
            raise ValidationError("Cada componente requiere una cuenta contable de impuestos activa.")
        component = TaxComponent(business=business, rate=rate, position=position, **data)
        validate_instance(component)
        component.save()
    rate.is_finalized = True
    rate.save(update_fields=["is_finalized", "updated_at"])
    record_change(
        business=business,
        actor=actor,
        resource="taxes",
        object_id=rate.pk,
        version=rate.version,
        action="published",
        before=None,
        after={**model_snapshot(rate), "components": [model_snapshot(c) for c in rate.components.all()]},
        event_type="tax_rate_published",
    )
    return rate


def calculate_tax(
    *,
    business: Business,
    tax_code: TaxCode,
    currency: BusinessCurrency,
    effective_date: date,
    amount: Decimal,
    amount_includes_tax: bool,
) -> dict[str, Any]:
    if (
        tax_code.business_id != business.pk
        or currency.business_id != business.pk
        or not tax_code.is_active
        or not currency.is_active
    ):
        raise ValidationError("Código o moneda inaccesible.")
    rate = (
        TaxRate.objects.filter(
            business=business, tax_code=tax_code, effective_date__lte=effective_date, is_finalized=True
        )
        .order_by("-effective_date")
        .first()
    )
    if rate is None:
        raise ValidationError("No existe una tarifa vigente para la fecha indicada.")
    precision = currency.currency.decimal_places
    amount = checked_amount(amount, precision)
    components = list(rate.components.all())
    component_amounts = []
    with localcontext() as ctx:
        ctx.prec = 64
        if rate.mode == TaxMode.TOTAL:
            component_amounts = [amount]
            base = Decimal(0)
        elif rate.mode == TaxMode.ZERO:
            base = amount
        else:
            positive_rates = sum((c.percentage for c in components if c.percentage > 0), Decimal(0))
            denominator = (
                Decimal(100) + positive_rates
                if amount_includes_tax and not rate.reverse_charge
                else Decimal(100)
            )
            component_amounts = [
                quantize_amount(amount * c.percentage / denominator, precision) for c in components
            ]
            positive_amounts = sum((a for a in component_amounts if a > 0), Decimal(0))
            base = amount - positive_amounts if amount_includes_tax and not rate.reverse_charge else amount
        tax = sum(component_amounts, Decimal(0))
        total = base if rate.reverse_charge else base + tax
        if total < 0:
            raise ValidationError("La retención supera el importe del documento.")
    return {
        "rate_id": str(rate.pk),
        "base_amount": str(quantize_amount(base, precision)),
        "tax_amount": str(quantize_amount(tax, precision)),
        "total_amount": str(quantize_amount(total, precision)),
        "reverse_charge": rate.reverse_charge,
        "currency_code": currency.currency_id,
        "components": [
            {
                "name": c.name,
                "percentage": str(c.percentage),
                "amount": str(a),
                "account_id": str(c.account_id) if c.account_id else None,
            }
            for c, a in zip(components, component_amounts, strict=True)
        ],
    }
