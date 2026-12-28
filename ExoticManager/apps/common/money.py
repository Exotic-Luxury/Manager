from decimal import ROUND_HALF_UP, Decimal, localcontext
from typing import Any

from rest_framework import serializers
from rest_framework.exceptions import ValidationError

MAX_AMOUNT = Decimal("10000000000000000")


def quantize_amount(amount: Decimal, decimal_places: int) -> Decimal:
    with localcontext() as context:
        context.prec = 64
        return amount.quantize(Decimal(1).scaleb(-decimal_places), rounding=ROUND_HALF_UP)


def checked_amount(amount: Decimal, precision: int) -> Decimal:
    if (
        not amount.is_finite()
        or amount < 0
        or amount >= MAX_AMOUNT
        or quantize_amount(amount, precision) != amount
    ):
        raise ValidationError("El importe debe ser positivo o cero y respetar la precisión de la moneda.")
    return amount


def convert_amount(amount: Decimal, rate: Decimal, precision: int) -> Decimal:
    with localcontext() as context:
        context.prec = 64
        result = quantize_amount(amount * rate, precision)
    if result >= MAX_AMOUNT or (amount > 0 and result == 0):
        raise ValidationError("La conversión excede la precisión contable o se redondea a cero.")
    return result


class ExactDecimalField(serializers.DecimalField):
    def to_internal_value(self, data: Any) -> Decimal:
        if not isinstance(data, str) or not data.strip():
            raise serializers.ValidationError("Envíe el importe decimal como cadena.")
        return super().to_internal_value(data)
