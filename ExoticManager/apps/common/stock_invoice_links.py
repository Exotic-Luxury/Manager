from decimal import Decimal
from typing import Any

from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q, Sum

from apps.common.models import VersionedRecord, tenant_key


class StockInvoiceLink(VersionedRecord):
    is_active = models.BooleanField(default=True)
    document: Any
    invoice: Any

    class Meta(VersionedRecord.Meta):
        abstract = True
        ordering = ["-created_at", "id"]
        constraints = [tenant_key(), models.UniqueConstraint(fields=["document"], condition=Q(is_active=True), name="%(app_label)s_active_invoice_link")]

    def clean(self) -> None:
        super().clean()
        document, invoice = self.document, self.invoice
        manager: Any = type(self)._default_manager
        if not self._state.adding:
            old = manager.get(pk=self.pk)
            if old.document_id != document.pk or old.invoice_id != invoice.pk or (not old.is_active and self.is_active):
                raise ValidationError("El vínculo histórico es inmutable. Emita un nuevo vínculo si es necesario.")
        elif not self.is_active:
            raise ValidationError("Un nuevo vínculo debe estar activo.")
        if not self.is_active:
            return
        if document.status != "posted" or invoice.status != "posted" or document.invoice_id or document.party_id != invoice.party_id:
            raise ValidationError("La recepción o entrega y la factura deben estar contabilizadas, corresponder al mismo tercero y tener movimientos autónomos.")
        if document.order_id and getattr(invoice, "purchase_order_id", getattr(invoice, "sales_order_id", None)) not in (None, document.order_id):
            raise ValidationError("El documento físico y la factura corresponden a órdenes diferentes.")
        linked_ids = manager.filter(invoice=invoice, is_active=True).exclude(pk=self.pk).values("document_id")
        stock_documents = type(document)._default_manager.filter(business=self.business,status="posted").filter(Q(pk=document.pk)|Q(pk__in=linked_ids)|Q(invoice=invoice))
        quantities = document.lines.model._default_manager.filter(document__in=stock_documents).order_by().values("inventory_item_id").annotate(total=Sum("quantity"))
        invoiced = {row["inventory_item_id"]:row["total"] for row in invoice.lines.filter(inventory_item__isnull=False).order_by().values("inventory_item_id").annotate(total=Sum("quantity"))}
        if any(row["total"]>invoiced.get(row["inventory_item_id"],Decimal(0)) for row in quantities):
            raise ValidationError("Las cantidades físicas vinculadas exceden las cantidades facturadas por artículo.")

