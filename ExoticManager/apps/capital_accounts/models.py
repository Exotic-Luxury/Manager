from django.core.exceptions import ValidationError
from django.db import models

from apps.common.models import ScopedRecord, VersionedNamedRecord, tenant_key
from apps.ledger.models import AccountKind
from apps.specialized.subledger_models import SubledgerAccount, SubledgerTransaction


class CapitalAccount(SubledgerAccount):
    def clean(self) -> None:
        super().clean()
        if self.control_account.group.kind != AccountKind.EQUITY or not self.currency.is_base:
            raise ValidationError("La cuenta de capital requiere patrimonio y moneda base.")


class CapitalSubaccount(VersionedNamedRecord):
    is_active = models.BooleanField(default=True)

    class Meta(VersionedNamedRecord.Meta):
        constraints = [
            tenant_key(),
            models.UniqueConstraint(fields=["business", "name"], name="capital_subaccount_name"),
        ]


class CapitalTransaction(SubledgerTransaction):
    account = models.ForeignKey(CapitalAccount, on_delete=models.PROTECT, related_name="transactions")
    subaccount = models.ForeignKey(CapitalSubaccount, on_delete=models.PROTECT, related_name="transactions")


class CapitalAllocation(ScopedRecord):
    posting_line = models.OneToOneField(
        "ledger.PostingLine", on_delete=models.PROTECT, related_name="capital_allocation"
    )
    subaccount = models.ForeignKey(CapitalSubaccount, on_delete=models.PROTECT)
