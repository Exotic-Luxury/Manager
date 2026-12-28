"""Safe, deterministic data presentation and PDF output for business documents."""

from dataclasses import dataclass
from decimal import Decimal
from io import BytesIO
from typing import Any
from xml.sax.saxutils import escape

from django.db.models import Model
from reportlab.graphics.barcode.qr import QrCodeWidget
from reportlab.graphics.shapes import Drawing
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from apps.business_settings.models import BusinessSettings
from apps.businesses.models import Business
from apps.document_templates.models import DocumentPresentation, DocumentResource


@dataclass(frozen=True)
class Presentation:
    title: str
    header: str
    footer: str
    accent_color: str


def presentation_for(business: Business, resource: str, document_id: Any) -> Presentation:
    row = (
        DocumentPresentation.objects.filter(business=business, resource=resource, document_id=document_id)
        .select_related("template")
        .prefetch_related("footers__footer")
        .first()
    )
    template = row.template if row else None
    footer = "\n\n".join(link.footer.content for link in row.footers.all()) if row else ""
    return Presentation(
        template.title or DocumentResource(resource).label if template else DocumentResource(resource).label,
        template.header if template else "",
        footer,
        template.accent_color if template else "#E3C922",
    )


def amount(value: Any) -> str:
    if isinstance(value, Decimal):
        formatted = format(value, "f")
        return formatted.rstrip("0").rstrip(".") if "." in formatted else formatted
    return str(value or "")


def line_values(document: Any) -> list[list[str]]:
    rows = []
    for line in document.lines.all() if hasattr(document, "lines") else []:
        item = (
            getattr(line, "inventory_item", None)
            or getattr(line, "non_inventory_item", None)
            or getattr(line, "account", None)
        )
        code = getattr(line, "item_code", "") or getattr(item, "code", "") or getattr(item, "item_code", "")
        description = line.description or getattr(item, "name", "")
        if hasattr(line, "debit"):
            detail = f"Débito {amount(line.debit)} / Crédito {amount(line.credit)} {line.currency_id and line.currency.currency_id or ''}"
        elif hasattr(line, "unit_price"):
            detail = f"{amount(line.quantity)} × {amount(line.unit_price)}"
            if line.tax_total:
                detail += f" | Impuesto {amount(line.tax_total)}"
        else:
            detail = amount(getattr(line, "quantity", ""))
        rows.append([code, description, detail, amount(getattr(line, "total", getattr(line, "amount", "")))])
    for allocation in document.allocations.all() if hasattr(document, "allocations") else []:
        rows.append(["", f"Factura {allocation.invoice.reference}", "Asignación", amount(allocation.amount)])
    if hasattr(document, "sent_amount"):
        rows.extend(
            [
                ["", document.from_bank.name, "Salida", amount(document.sent_amount)],
                ["", document.to_bank.name, "Entrada", amount(document.received_amount)],
            ]
        )
    return rows


def render_pdf(business: Business, resource: str, instance: Model) -> bytes:
    document: Any = instance
    style = presentation_for(business, resource, document.pk)
    preferences = BusinessSettings.objects.filter(business=business).first()
    buffer = BytesIO()
    report = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=42,
        rightMargin=42,
        topMargin=42,
        bottomMargin=42,
        title=f"{style.title} {document.reference}",
        author=business.name,
    )
    styles = getSampleStyleSheet()
    body = ParagraphStyle("body", parent=styles["BodyText"], fontSize=9, leading=13, splitLongWords=True)
    heading = ParagraphStyle(
        "heading", parent=styles["Heading1"], fontSize=17, leading=22, textColor=colors.HexColor("#242424")
    )

    def paragraph(value: Any, paragraph_style: ParagraphStyle = body) -> Paragraph:
        return Paragraph(escape(str(value or "")).replace("\n", "<br/>"), paragraph_style)

    from apps.custom_fields.extended_registry import EXTENDED_TARGETS
    from apps.custom_fields.extended_values import document_summary
    from apps.custom_fields.images import validated_image_bytes

    custom: dict[str, Any] = (
        document_summary(business, resource, document)
        if resource in EXTENDED_TARGETS
        else {"header": {"values": []}, "lines": []}
    )

    def field_elements(fields, top=None):
        result = []
        for field in fields:
            value = field["value"]
            if (
                not field["display_on_view"]
                or value is None
                or value == ""
                or (top is not None and field["show_at_top"] != top)
            ):
                continue
            if field["field_type"] == "image":
                result.append(paragraph(field["name"]))
                try:
                    raw = validated_image_bytes(value)
                except ValueError:
                    result.append(paragraph("Imagen no disponible"))
                    continue
                pic = Image(BytesIO(raw))
                pic._restrictSize(110, 80)
                result.append(pic)
            elif field["field_type"] == "qr_code":
                result.append(paragraph(field["name"]))
                qr = QrCodeWidget(value)
                x0, y0, x1, y1 = qr.getBounds()
                width = x1 - x0
                height = y1 - y0
                drawing = Drawing(64, 64, transform=[64 / width, 0, 0, 64 / height, 0, 0])
                drawing.add(qr)
                result.append(drawing)
            else:
                text = (
                    "Sí"
                    if value is True
                    else "No"
                    if value is False
                    else ", ".join(value)
                    if isinstance(value, list)
                    else str(value)
                )
                result.append(paragraph(f"{field['name']}: {text}"))
        return result

    elements = [
        paragraph(
            preferences.legal_name if preferences and preferences.legal_name else business.name, heading
        )
    ]
    if preferences and preferences.billing_address:
        elements.append(paragraph(preferences.billing_address))
    elements.extend(
        [
            Spacer(1, 14),
            paragraph(f"{style.title} {document.reference}", heading),
            paragraph(f"Estado: {document.get_status_display()}"),
            paragraph(f"Fecha: {getattr(document, 'document_date', getattr(document, 'entry_date', ''))}"),
        ]
    )
    if style.header:
        elements.append(paragraph(style.header))
    elements.extend(field_elements(custom["header"]["values"], True))
    if getattr(document, "party_name", ""):
        elements.append(paragraph(f"Tercero: {document.party_name}"))
    for field in ("party_tax_identifier", "billing_address", "description"):
        value = getattr(document, field, "")
        if value:
            elements.append(paragraph(value))
    for field, label in [
        ("due_date", "Vencimiento"),
        ("bank_account", "Banco"),
        ("location", "Almacén"),
        ("destination", "Destino"),
    ]:
        value = getattr(document, field, None)
        if value:
            elements.append(paragraph(f"{label}: {getattr(value, 'name', value)}"))
    data: list[list[Any]] = [[paragraph(v) for v in ["Código", "Concepto", "Detalle", "Importe"]]] + [
        [paragraph(value) for value in row] for row in line_values(document)
    ]
    for line in custom["lines"]:
        position = line["position"]
        if 0 < position < len(data):
            description = data[position][1]
            metadata = field_elements(line["values"])
            if metadata:
                data[position][1] = [description, *metadata]
    table = Table(data, colWidths=[80, 195, 145, 90], repeatRows=1, hAlign="LEFT")
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(style.accent_color)),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LINEBELOW", (0, 0), (-1, -1), 0.35, colors.HexColor("#dedede")),
                ("TOPPADDING", (0, 0), (-1, -1), 7),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
            ]
        )
    )
    elements.extend([Spacer(1, 14), table, Spacer(1, 14)])
    currency = getattr(getattr(document, "currency", None), "currency_id", "") or business.currency_code
    for field, label in [
        ("subtotal", "Subtotal"),
        ("tax_total", "Impuestos"),
        ("withholding_total", "Retención"),
        ("total", "Total"),
    ]:
        if hasattr(document, field):
            elements.append(
                paragraph(
                    f"{label}: {amount(getattr(document, field))} {currency}",
                    heading if field == "total" else body,
                )
            )
    elements.extend(field_elements(custom["header"]["values"], False))
    if style.footer:
        elements.extend([Spacer(1, 14), paragraph(style.footer)])
    report.build(elements)
    return buffer.getvalue()
