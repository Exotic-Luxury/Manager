from hashlib import sha256
from typing import cast
from uuid import UUID

from django.db import models, transaction
from django.http import Http404
from rest_framework.exceptions import ValidationError

from apps.attachments.models import Attachment, StoredFile
from apps.audit.services import model_snapshot, record_change
from apps.businesses.access import lock_business, require_module
from apps.businesses.models import Business
from apps.common.concurrency import require_version
from apps.credit_notes.models import CreditNote
from apps.customers.models import Customer
from apps.debit_notes.models import DebitNote
from apps.folders.models import Folder
from apps.journal_entries.models import JournalEntry
from apps.payments.models import Payment
from apps.purchase_invoices.models import PurchaseInvoice
from apps.purchase_orders.models import PurchaseOrder
from apps.purchase_quotes.models import PurchaseQuote
from apps.receipts.models import Receipt
from apps.sales_invoices.models import SalesInvoice
from apps.sales_orders.models import SalesOrder
from apps.sales_quotes.models import SalesQuote
from apps.suppliers.models import Supplier
from apps.users.models import User

MAX_FILE_BYTES = 4 * 1024 * 1024
TARGETS: dict[str, type[models.Model]] = {
    "folders": Folder, "customers": Customer, "suppliers": Supplier,
    "sales_quotes": SalesQuote, "purchase_quotes": PurchaseQuote,
    "sales_orders": SalesOrder, "purchase_orders": PurchaseOrder,
    "sales_invoices": SalesInvoice, "purchase_invoices": PurchaseInvoice,
    "credit_notes": CreditNote, "debit_notes": DebitNote,
    "payments": Payment, "receipts": Receipt, "journal_entries": JournalEntry,
}
MODEL_RESOURCES = {model._meta.label_lower: resource for resource, model in TARGETS.items()}


def target(business: Business, actor: User, resource: str, key: UUID, *, write: bool = False) -> None:
    model = TARGETS.get(resource)
    if model is None:
        raise ValidationError("Tipo de documento no permitido para adjuntos.")
    require_module(actor, business, resource, write=write)
    if not model._default_manager.filter(business=business, pk=key).exists():
        raise Http404


@transaction.atomic
def upload(
    *, business: Business, actor: User, resource: str, document_id: UUID,
    name: str, content_type: str, content: bytes,
) -> Attachment:
    business = lock_business(actor, business, "attachments")
    target(business, actor, resource, document_id, write=True)
    name = name.replace("\\", "/").rsplit("/", 1)[-1]
    if not name or any(ord(char) < 32 for char in name) or len(name) > 255:
        raise ValidationError("Nombre de archivo inválido.")
    if not 0 < len(content) <= MAX_FILE_BYTES:
        raise ValidationError("El archivo debe contener datos y no superar 4 MiB.")
    digest = sha256(content).hexdigest()
    file, _ = StoredFile.objects.get_or_create(
        business=business, sha256=digest, defaults={"content": content, "size": len(content)}
    )
    if file.size != len(content) or sha256(bytes(file.content)).hexdigest() != digest:
        raise ValidationError("El archivo almacenado requiere revisión de integridad.")
    attachment, created = Attachment.objects.get_or_create(
        business=business, file=file, name=name,
        document_resource=resource, document_id=document_id, kind="upload",
        defaults={"content_type": content_type[:255]},
    )
    if not created:
        return attachment
    record_change(
        business=business, actor=actor, resource="attachments", object_id=cast(UUID, attachment.pk),
        version=attachment.version, action="created", before=None, after=model_snapshot(attachment),
    )
    return attachment


@transaction.atomic
def remove(*, business: Business, actor: User, key: UUID, version: int) -> None:
    business = lock_business(actor, business, "attachments")
    attachment = Attachment.objects.select_for_update().filter(business=business, pk=key).first()
    if attachment is None:
        raise Http404
    require_version(attachment.version, version)
    if attachment.kind != "upload":
        raise ValidationError("El adjunto histórico forma parte de la migración y debe conservarse.")
    if attachment.document_id is None:
        raise ValidationError("El adjunto no tiene documento vinculado.")
    target(business, actor, attachment.document_resource, attachment.document_id, write=True)
    file_id = attachment.file_id
    record_change(
        business=business, actor=actor, resource="attachments", object_id=cast(UUID, attachment.pk),
        version=attachment.version + 1, action="deleted", before=model_snapshot(attachment), after=None,
    )
    attachment.delete()
    if not Attachment.objects.filter(file_id=file_id).exists():
        StoredFile.objects.filter(business=business, pk=file_id).delete()
