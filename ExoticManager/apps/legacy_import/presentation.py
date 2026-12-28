"""Migrate document preferences and text-only correspondence without executing legacy markup."""

import re
from html.parser import HTMLParser
from uuid import uuid5

from apps.document_templates.models import DocumentFooter, DocumentPresentation, PresentationFooter
from apps.emails.models import EmailTemplate
from apps.legacy_import.catalogs import CatalogLoader, persisted
from apps.legacy_import.dataset import MigrationError

FOOTER_TYPES = {
    f"{kind}_footer": resource
    for kind, resource in {
        "sales_invoice": "sales_invoices",
        "purchase_invoice": "purchase_invoices",
        "sales_quote": "sales_quotes",
        "purchase_quote": "purchase_quotes",
        "sales_order": "sales_orders",
        "purchase_order": "purchase_orders",
        "credit_note": "credit_notes",
        "debit_note": "debit_notes",
        "payment": "payments",
        "receipt": "receipts",
        "goods_receipt": "goods_receipts",
        "delivery_note": "delivery_notes",
        "journal_entry": "journal_entries",
        "inter_account_transfer": "inter_account_transfers",
    }.items()
}
EMAIL_TYPES = {
    f"email_template_for_{kind.removesuffix('_footer')}": resource
    for kind, resource in FOOTER_TYPES.items()
    if resource not in ("journal_entries", "inter_account_transfers", "goods_receipts")
}
LEGACY_FIELDS = {
    "BusinessName": "business_name",
    "InvoiceNumber": "reference",
    "Reference": "reference",
    "DocumentNumber": "reference",
    "CustomerName": "party_name",
    "SupplierName": "party_name",
    "ContactName": "party_name",
    "TotalAmount": "total",
    "DueDate": "due_date",
    "Date": "document_date",
    "IssueDate": "document_date",
    "Currency": "currency_code",
    "OrderNumber": "reference",
    "QuoteNumber": "reference",
    "ReceiptNumber": "reference",
    "PaymentNumber": "reference",
    "CreditNoteNumber": "reference",
    "DebitNoteNumber": "reference",
}


class PlainText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.ignored = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.ignored += 1
        elif not self.ignored and tag in ("br", "p", "div", "li", "tr"):
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.ignored = max(0, self.ignored - 1)
        elif not self.ignored and tag in ("p", "div", "li", "tr"):
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.ignored:
            self.parts.append(data)


def plain_text(markup: str) -> str:
    parser = PlainText()
    parser.feed(markup)
    return "\n".join(part.strip() for part in "".join(parser.parts).splitlines() if part.strip())


def translate_template(value: str) -> str:
    def substitute(match: re.Match[str]) -> str:
        key = match.group(1)
        if key not in LEGACY_FIELDS:
            raise MigrationError(f"Campo de combinación de correo sin equivalencia: {key}")
        return "{{" + LEGACY_FIELDS[key] + "}}"

    return re.sub(r"(?<!\{)\{([A-Za-z][A-Za-z0-9_]*)\}(?!\})", substitute, value)


class PresentationLoader(CatalogLoader):
    def load_preferences(self) -> None:
        for row in self.of_type(*FOOTER_TYPES):
            data = self.data(row)
            resource = FOOTER_TYPES[row.source_type]
            key = str(row.source_object_id)
            markup = data.get("content") or ""
            name = data.get("name") or "Pie de página histórico"
            if DocumentFooter.objects.filter(business=self.business, resource=resource, name=name).exists():
                name = f"{name[:210]} ({key})"
            footer = persisted(
                DocumentFooter,
                id=self.destination_id(DocumentFooter, key),
                business=self.business,
                resource=resource,
                name=name,
                content=plain_text(markup),
                legacy_markup=markup,
                is_active=not data.get("inactive", False),
            )
            self.link(row, footer)
        for row in self.rows.values():
            if row.source_type not in EMAIL_TYPES:
                continue
            data = self.data(row)
            resource = EMAIL_TYPES[row.source_type]
            key = str(row.source_object_id)
            subject = data.get("subject") or ""
            body = data.get("message_body") or ""
            template = persisted(
                EmailTemplate,
                id=self.destination_id(EmailTemplate, key),
                business=self.business,
                resource=resource,
                name="Plantilla histórica",
                subject=translate_template(subject),
                body=translate_template(body),
                legacy_subject=subject,
                legacy_body=body,
            )
            self.link(row, template)
        for row in self.rows.values():
            footer_kind = row.source_type + "_footer"
            if footer_kind not in FOOTER_TYPES or row.payload["prototype"] or not row.destination_id:
                continue
            data = self.data(row)
            field = row.source_type + "_footers"
            if not data.get("has_" + field) or not data.get(field):
                continue
            resource = FOOTER_TYPES[footer_kind]
            presentation = DocumentPresentation.objects.create(
                id=uuid5(self.business.pk, f"document-presentation:{row.source_object_id}"),
                business=self.business,
                resource=resource,
                document_id=row.destination_id,
            )
            for position, footer_id in enumerate(data[field], 1):
                selected_footer = self.ref(footer_id, DocumentFooter)
                if selected_footer is None or selected_footer.resource != resource:
                    raise MigrationError("Pie de página histórico sin correspondencia.")
                PresentationFooter.objects.create(
                    business=self.business,
                    presentation=presentation,
                    footer=selected_footer,
                    position=position,
                    resource=resource,
                )
