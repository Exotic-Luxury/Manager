from django.db import models

from apps.common.models import BusinessRecord, VersionedNamedRecord, tenant_key


class Customer(VersionedNamedRecord):
    code = models.CharField(max_length=255, blank=True)
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=64, blank=True)
    billing_address = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)
    currency = models.ForeignKey(
        "currencies.BusinessCurrency", null=True, blank=True, on_delete=models.PROTECT
    )
    control_account = models.ForeignKey("ledger.Account", null=True, blank=True, on_delete=models.PROTECT)
    division = models.ForeignKey("divisions.Division", null=True, blank=True, on_delete=models.PROTECT)
    tax_identifier = models.CharField(max_length=80, blank=True)
    payment_terms_days = models.PositiveIntegerField(default=0)

    class Meta(VersionedNamedRecord.Meta):
        constraints = [tenant_key()]
        indexes = [models.Index(fields=["business", "code"], name="customer_business_code_idx"),
            models.Index(fields=["business", "name", "id"], name="customer_business_name_idx"),
        ]

    def clean(self) -> None:
        super().clean()
        from django.core.exceptions import ValidationError

        from apps.ledger.models import AccountRole

        if self.control_account is not None and self.control_account.role != AccountRole.RECEIVABLE:
            raise ValidationError({"control_account": "Seleccione una cuenta por cobrar."})


class CustomerCreateRequest(BusinessRecord):
    actor = models.ForeignKey("users.User", on_delete=models.PROTECT)
    key = models.CharField(max_length=128)
    request_hash = models.CharField(max_length=64)
    response = models.JSONField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["business", "actor", "key"], name="unique_customer_create_request"
            )
        ]
