from django.conf import settings
from django.db import models

from apps.common.models import VersionedRecord


class CustomerPortal(VersionedRecord):
    customer = models.OneToOneField("customers.Customer", on_delete=models.PROTECT, related_name="portal")
    is_active = models.BooleanField(default=True)
    show_quotes = models.BooleanField(default=True)
    show_orders = models.BooleanField(default=True)
    show_invoices = models.BooleanField(default=True)
    show_receipts = models.BooleanField(default=True)
    show_credit_notes = models.BooleanField(default=True)
    show_delivery_notes = models.BooleanField(default=True)


class PortalAccessGrant(VersionedRecord):
    portal = models.ForeignKey(CustomerPortal, on_delete=models.PROTECT, related_name="grants")
    label = models.CharField(max_length=100)
    token_digest = models.CharField(max_length=64, unique=True, editable=False)
    issued_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    expires_at = models.DateTimeField()
    revoked_at = models.DateTimeField(null=True, blank=True)
    last_used_at = models.DateTimeField(null=True, blank=True)
