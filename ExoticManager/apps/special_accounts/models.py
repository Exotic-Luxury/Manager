from django.db import models

from apps.specialized.subledger_models import SubledgerAccount, SubledgerTransaction


class SpecialAccount(SubledgerAccount):
    tax_code = models.ForeignKey("taxes.TaxCode", null=True, blank=True, on_delete=models.PROTECT)


class SpecialAccountTransaction(SubledgerTransaction):
    account = models.ForeignKey(SpecialAccount, on_delete=models.PROTECT, related_name="transactions")
    tax_code = models.ForeignKey("taxes.TaxCode", null=True, blank=True, on_delete=models.PROTECT)
    amount_includes_tax = models.BooleanField(default=False)
