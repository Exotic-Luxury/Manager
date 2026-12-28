from hashlib import sha256
from uuid import uuid4

import pytest
from django.core import mail
from django.db import IntegrityError, transaction
from test_documents import commercial, get, request, trade, url  # noqa: F401
from test_finance import finance  # noqa: F401

from apps.document_templates.models import DocumentPresentation, PresentationFooter
from apps.emails.models import DeliveryState, EmailDelivery, EmailMessage
from apps.emails.operations import claim_delivery, send_one
from apps.ledger.models import Posting

pytestmark = pytest.mark.django_db(transaction=True)


def test_document_presentation_pdf_and_email_delivery(trade, settings):  # noqa: F811
    f = trade
    settings.MAILERS = {"default": {"BACKEND": "django.core.mail.backends.locmem.EmailBackend"}}
    settings.OPERATIONAL_EMAIL_FROM = "sender@example.test"
    template = request(
        f,
        "document_templates",
        {
            "name": "Corporativa",
            "resource": "sales_invoices",
            "title": "Factura comercial",
            "header": "Envío nacional",
            "accent_color": "#E3C922",
        },
    )
    footer = request(
        f,
        "document_footers",
        {"name": "Condiciones", "resource": "sales_invoices", "content": "Pago a treinta días."},
    )
    second = request(
        f,
        "document_footers",
        {"name": "Contacto", "resource": "sales_invoices", "content": "Gracias por su compra."},
    )
    wrong = request(
        f,
        "document_footers",
        {"name": "Otro tipo", "resource": "purchase_invoices", "content": "No corresponde."},
    )
    invoice = request(f, "sales_invoices", commercial(f, sale=True, reference="MAIL-1"))
    path = f"document_presentations/sales_invoices/{invoice['id']}"
    request(
        f,
        path,
        {"template_id": template["id"], "footer_ids": [wrong["id"]]},
        method="put",
        version=0,
        expected=400,
    )
    style = request(
        f,
        path,
        {"template_id": template["id"], "footer_ids": [footer["id"], second["id"]]},
        method="put",
        version=0,
        expected=200,
    )
    assert (
        style["footer"] == "Pago a treinta días.\n\nGracias por su compra."
        and style["title"] == "Factura comercial"
    )
    assert request(f, path, method="get", expected=200)["footer_ids"] == [footer["id"], second["id"]]
    row = DocumentPresentation.objects.get(document_id=invoice["id"])
    with pytest.raises(IntegrityError), transaction.atomic():
        PresentationFooter.objects.create(
            business=f["business"],
            resource="sales_invoices",
            presentation=row,
            footer_id=wrong["id"],
            position=3,
        )
    invoice = request(f, f"sales_invoices/{invoice['id']}/post", {}, version=invoice["version"], expected=200)
    pdf = f["client"].get(url(f, f"document_pdf/sales_invoices/{invoice['id']}"))
    assert pdf.status_code == 200 and pdf["Content-Type"] == "application/pdf"
    assert b"".join(pdf.streaming_content).startswith(b"%PDF")
    mail_template = request(
        f,
        "email_templates",
        {
            "name": "Factura correo",
            "resource": "sales_invoices",
            "subject": "Factura {{reference}}",
            "body": "Hola {{party_name}}. Total {{total}} {{currency_code}}.",
        },
    )
    assert request(
        f,
        "email_templates",
        {"name": "Inválida", "resource": "sales_invoices", "subject": "{{secret_key}}", "body": ""},
        expected=400,
    )
    preview = request(
        f,
        "emails/preview",
        {"resource": "sales_invoices", "document_id": invoice["id"], "template_id": mail_template["id"]},
        expected=200,
    )
    assert preview["subject"] == "Factura MAIL-1" and "119 COP" in preview["body"]
    payload = {
        "resource": "sales_invoices",
        "document_id": invoice["id"],
        "request_id": str(uuid4()),
        "recipient": "recipient@example.test",
        "subject": preview["subject"],
        "body": preview["body"],
    }
    sent = request(f, "emails", payload, expected=202)
    assert sent["status"] == "pending" and request(f, "emails", payload, expected=202)["id"] == sent["id"]
    assert EmailMessage.objects.filter(business=f["business"]).count() == 1
    request(f, "emails", {**payload, "recipient": "another@example.test"}, expected=400)
    assert send_one()
    row = get(f, "emails/" + sent["id"])
    assert row["status"] == "sent"
    assert len(mail.outbox) == 1 and mail.outbox[0].to == ["recipient@example.test"]
    attachment = mail.outbox[0].attachments[0]
    assert (
        attachment.mimetype == "application/pdf"
        and sha256(attachment.content).hexdigest() == row["pdf_sha256"]
    )
    downloaded = f["client"].get(url(f, f"emails/{sent['id']}/download"))
    assert (
        downloaded.status_code == 200
        and sha256(b"".join(downloaded.streaming_content)).hexdigest() == row["pdf_sha256"]
    )
    interrupted = request(f, "emails", {**payload, "request_id": str(uuid4())}, expected=202)
    assert claim_delivery().message_id == EmailMessage.objects.get(pk=interrupted["id"]).pk
    assert not send_one()
    assert EmailDelivery.objects.get(message_id=interrupted["id"]).status == DeliveryState.UNCERTAIN
    assert len(mail.outbox) == 1 and Posting.objects.filter(business=f["business"]).count() == 1
    assert get(f, "ledger/trial_balance")["balanced"]


def test_native_manager_document_preferences():
    from pathlib import Path
    from uuid import UUID

    from apps.document_templates.rendering import presentation_for
    from apps.emails.models import EmailTemplate
    from apps.legacy_import.dataset import read_snapshot
    from apps.legacy_import.services import load_snapshot
    from apps.sales_invoices.models import SalesInvoice
    from apps.users.models import User

    snapshot = read_snapshot(Path(__file__).parent / "fixtures/legacy_document_presentation")
    actor = User.objects.create_superuser("document_etl", password="test-only-presentation-password")
    target = UUID("1d2e5ed9-946c-45fd-ad52-4db7ee39c390")
    run = load_snapshot(snapshot, target, actor)
    assert run.status == "reconciled", list(run.issues.values("code", "detail"))
    invoice = SalesInvoice.objects.get(business=run.business, reference="CORREO-1")
    presentation = presentation_for(run.business, "sales_invoices", invoice.pk)
    assert (
        presentation.footer
        == "Pago a 30 días.\nGracias por su compra.\n\nContabilidad: contacto@example.test"
    )
    template = EmailTemplate.objects.get(business=run.business, resource="sales_invoices")
    assert (
        template.subject == "Factura {{reference}}"
        and "Hola {{party_name}}, total {{total}}." == template.body
    )
    assert template.legacy_subject == "Factura {InvoiceNumber}"
    assert load_snapshot(snapshot, target, actor).pk == run.pk
