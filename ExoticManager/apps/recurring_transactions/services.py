from calendar import monthrange
from datetime import date, timedelta
from typing import Any

from django.apps import apps
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.audit.services import model_snapshot, record_change
from apps.businesses.access import lock_business, require_module
from apps.common.cash_services import PAYMENT, RECEIPT, save_cash
from apps.common.catalog import create_record, validate_instance
from apps.common.document_services import (
    PURCHASE_INVOICE,
    PURCHASE_ORDER,
    PURCHASE_QUOTE,
    SALES_INVOICE,
    SALES_ORDER,
    SALES_QUOTE,
    save_commercial,
)
from apps.journal_entries.services import create_journal
from apps.payslips.models import Payslip, PayslipLine
from apps.recurring_transactions.models import Frequency, RecurringOccurrence, RecurringSchedule

COMMERCIAL = {
    spec.resource: spec
    for spec in (SALES_INVOICE, PURCHASE_INVOICE, SALES_QUOTE, PURCHASE_QUOTE, SALES_ORDER, PURCHASE_ORDER)
}
CASH = {spec.resource: spec for spec in (PAYMENT, RECEIPT)}
TARGETS = {
    **{key: spec.model._meta.label_lower for key, spec in COMMERCIAL.items()},
    **{key: spec.model._meta.label_lower for key, spec in CASH.items()},
    "journal_entries": "journal_entries.JournalEntry",
    "inter_account_transfers": "inter_account_transfers.InterAccountTransfer",
    "payslips": "payslips.Payslip",
}


def template_for(schedule: RecurringSchedule):
    model = apps.get_model(TARGETS[schedule.resource])
    template = model._default_manager.filter(business=schedule.business, pk=schedule.template_id).first()
    if template is None:
        raise ValidationError("La plantilla recurrente ya no está disponible.")
    return template


def next_occurrence(day: date, frequency: str, interval: int, anchor_day: int) -> date:
    if frequency in (Frequency.DAILY, Frequency.WEEKLY):
        return day + timedelta(days=interval * (7 if frequency == Frequency.WEEKLY else 1))
    months = interval * (12 if frequency == Frequency.YEARLY else 1)
    index = day.year * 12 + day.month - 1 + months
    year, month = divmod(index, 12)
    month += 1
    return date(year, month, min(anchor_day, monthrange(year, month)[1]))


def line_data(line, fields: tuple[str, ...]) -> dict[str, Any]:
    return {field: getattr(line, field) for field in fields}


def clone(schedule: RecurringSchedule, day: date):
    business = schedule.business
    actor = schedule.created_by
    resource = schedule.resource
    require_module(actor, business, resource, write=True)
    template = template_for(schedule)
    if resource in COMMERCIAL:
        spec = COMMERCIAL[resource]
        fields = line_data(
            template,
            (
                "party",
                "currency",
                "division",
                "description",
                "amount_includes_tax",
                "withholding_percent",
                "withholding_amount",
                "withholding_account",
            ),
        )
        fields["document_date"] = day
        if hasattr(template, "due_date"):
            fields["due_date"] = (
                day + (template.due_date - template.document_date)
                if template.due_date and template.document_date
                else day
            )
        if hasattr(template, "expected_date") and template.expected_date and template.document_date:
            fields["expected_date"] = day + (template.expected_date - template.document_date)
        if hasattr(template, "physical_location"):
            fields["physical_location"] = template.physical_location
        fields["lines"] = [
            line_data(
                line,
                (
                    "inventory_item",
                    "non_inventory_item",
                    "account",
                    "tax_code",
                    "description",
                    "quantity",
                    "unit_price",
                    "discount_percent",
                    "discount_amount",
                    "project",
                ),
            )
            for line in (template.regular_lines if resource=="purchase_invoices" else template.lines.all())
        ]
        if resource == "purchase_invoices":
            fields["landed_costs"] = [line_data(charge,("amount","description","tax_code")) for charge in template.landed_costs.all()]
        return save_commercial(spec=spec, business=business, actor=actor, data=fields)
    if resource in CASH:
        if template.advance_from_id or template.allocations.exists():
            raise ValidationError(
                "Configure una plantilla de pago directo o anticipo sin asignaciones previas."
            )
        fields = line_data(
            template, ("party", "currency", "division", "description", "bank_account", "advance_amount")
        )
        fields["document_date"] = day
        fields["lines"] = [
            line_data(line, ("account", "description", "amount", "project")) for line in template.lines.all()
        ]
        fields["allocations"] = []
        return save_cash(spec=CASH[resource], business=business, actor=actor, data=fields)
    if resource == "journal_entries":
        lines = [
            line_data(line, ("account", "currency", "debit", "credit", "division", "project", "description"))
            for line in template.lines.all()
        ]
        return create_journal(
            business=business, actor=actor, entry_date=day, description=template.description, lines=lines
        )
    if resource == "inter_account_transfers":
        return create_record(
            type(template),
            business=business,
            actor=actor,
            resource=resource,
            data={
                **line_data(
                    template, ("from_bank", "to_bank", "sent_amount", "received_amount", "description")
                ),
                "document_date": day,
            },
        )
    period = template.period_end - template.period_start
    record = Payslip(
        business=business,
        employee=template.employee,
        document_date=day,
        description=template.description,
        period_start=day - period,
        period_end=day,
    )
    validate_instance(record)
    record.save()
    for line in template.lines.all():
        copied = PayslipLine(
            business=business,
            document=record,
            position=line.position,
            **line_data(line, ("item", "description", "quantity", "unit_price", "division", "project")),
        )
        validate_instance(copied)
        copied.save()
    record_change(
        business=business,
        actor=actor,
        resource=resource,
        object_id=record.pk,
        version=record.version,
        action="created",
        before=None,
        after=model_snapshot(record),
    )
    return record


@transaction.atomic
def generate_one(schedule_id, cutoff: date) -> RecurringOccurrence | None:
    candidate = RecurringSchedule.objects.select_related("created_by", "business").get(pk=schedule_id)
    if not candidate.created_by.is_active:
        raise ValidationError("El responsable de la serie está inactivo.")
    business = lock_business(candidate.created_by, candidate.business, "recurring_transactions")
    schedule = (
        RecurringSchedule.objects.select_for_update()
        .select_related("created_by", "business")
        .get(pk=schedule_id, business=business)
    )
    if not schedule.is_active or schedule.next_date > cutoff:
        return None
    if schedule.end_date and schedule.next_date > schedule.end_date:
        schedule.is_active = False
        schedule.version += 1
        schedule.save(update_fields=["is_active", "version", "updated_at"])
        return None
    day = schedule.next_date
    existing = schedule.occurrences.filter(scheduled_date=day).first()
    if existing is None:
        record = clone(schedule, day)
        existing = RecurringOccurrence.objects.create(
            business=business,
            schedule=schedule,
            scheduled_date=day,
            resource=schedule.resource,
            document_id=record.pk,
        )
    before = model_snapshot(schedule)
    schedule.next_date = next_occurrence(day, schedule.frequency, schedule.interval, schedule.anchor_day)
    schedule.is_active = not schedule.end_date or schedule.next_date <= schedule.end_date
    schedule.last_error = ""
    schedule.retry_after = None
    schedule.version += 1
    schedule.save()
    record_change(
        business=business,
        actor=schedule.created_by,
        resource="recurring_transactions",
        object_id=schedule.pk,
        version=schedule.version,
        action="occurrence_generated",
        before=before,
        after={**model_snapshot(schedule), "document_id": str(existing.document_id)},
    )
    return existing


def process_due() -> bool:
    now = timezone.now()
    due = (
        RecurringSchedule.objects.filter(
            is_active=True,
            next_date__lte=timezone.localdate(),
            business__is_active=True,
            business__migration_status="active",
        )
        .filter(Q(retry_after__isnull=True) | Q(retry_after__lte=now))
        .order_by("next_date", "id")
        .values_list("id", flat=True)
        .first()
    )
    if due is None:
        return False
    try:
        generate_one(due, timezone.localdate())
    except Exception as exc:
        RecurringSchedule.objects.filter(pk=due, is_active=True).update(
            last_error=type(exc).__name__, retry_after=now + timedelta(minutes=5)
        )
    return True
