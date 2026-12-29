"""Translate supported metadata without granting broader access than the source."""

from __future__ import annotations

from typing import Any
from uuid import uuid5

from apps.business_settings.models import BusinessSettings
from apps.businesses.models import BusinessMembership, BusinessModule, Role
from apps.custom_fields.api import normalize_value
from apps.custom_fields.extended_registry import MODEL_RESOURCES
from apps.custom_fields.models import (
    TARGETS,
    CustomFieldDefinition,
    CustomFieldValue,
    ExtendedFieldRecord,
    ExtendedFieldValue,
)
from apps.divisions.models import Division
from apps.legacy_import.catalogs import CatalogLoader, day, persisted
from apps.legacy_import.dataset import MigrationError
from apps.reports.api import verify_preset
from apps.reports.models import SavedReport
from apps.users.models import User

REPORTS = {
    "trial_balance": "trial_balance",
    "balance_sheet": "balance_sheet",
    "profit_and_loss_statement": "profit_and_loss",
}
FIELD_TYPES = {
    "custom_field": None,
    "text_custom_field": "text",
    "number_custom_field": "number",
    "date_custom_field": "date",
    "checkbox_custom_field": "checkbox",
    "multiple_value_custom_field": "multi_select",
    "image_custom_field": "image",
}
PLACEMENTS = {
    "ec37c11e-2b67-49c6-8a58-6eccb7dd75ee": "customers",
    "6d2dc48d-2053-4e45-8330-285ebd431242": "suppliers",
    "0dbdbf8a-d80c-48e6-b453-bb7862445b7c": "inventory_items",
    "7affe9ee-731f-4936-8acf-15cae7bcacee": "non_inventory_items",
    "7f368d97-8b7f-4b39-b156-dc66afd9496a": "taxes",
    "5170f738-cfba-42e3-bb8e-a7d5c5ab66f2": "projects",
    "1408c33b-6284-4f50-9e31-48cbea21f3cf": "bank_and_cash_accounts",
    "ba89de75-cb87-4bde-b20f-314f01b31037": "sales_quotes",
    "2b604a37-c978-4592-955b-428b9c891c1d": "sales_quote_lines",
    "38d606f7-6358-4ace-9d1d-f6c0b9ea9d68": "purchase_quotes",
    "2da30cfc-2e68-44db-aecd-83be44cd2bbf": "purchase_quote_lines",
    "2dac5598-128d-4954-b2e4-21515047b3a7": "sales_orders",
    "b8660bf5-d93b-4572-8edf-19bec47fb915": "sales_order_lines",
    "a26bbea1-57aa-4fd9-b7c9-e26b83114385": "purchase_orders",
    "15e955cc-ec9b-4396-990e-b732fb74c57c": "purchase_order_lines",
    "ad12b60b-23bf-4421-94df-8be79cef533e": "sales_invoices",
    "c37e4421-591a-4440-90ef-c5c9421e7948": "sales_invoice_lines",
    "58b9eb90-f6b8-4abc-8ea1-12fd77b8336e": "purchase_invoices",
    "b4ab284f-2b63-40b2-90ab-0daf35a0f7c5": "purchase_invoice_lines",
    "245e5943-0092-409d-96ae-e2ee10eac75b": "credit_notes",
    "4f819a77-dabc-4e28-8c99-172a1f595f3f": "credit_note_lines",
    "274fc6d0-2eac-43d0-8286-79c856e644aa": "debit_notes",
    "8c867cbb-cafd-4b34-b1af-f4187247bb82": "debit_note_lines",
    "7662b887-c8d8-486e-98fd-f9dbcd41c6dc": "receipts",
    "4ab2302c-def1-49ec-abbf-b9a6dd393254": "receipt_lines",
    "79f99d26-e43a-4ecb-a9c9-0774601a9b2e": "payments",
    "21ae8f9b-6289-4461-9267-c89617c42363": "payment_lines",
    "866217a4-f841-47de-a4e6-87152405c88d": "goods_receipts",
    "ef68acfa-1a35-49f6-9c74-487a8af1dfdc": "goods_receipt_lines",
    "a0f6a539-f6a4-4a38-a69a-546a608a1f6d": "delivery_notes",
    "50ac9f9d-b5f7-4787-8b12-db520db2ad70": "delivery_note_lines",
    "7eaafddc-54c9-4235-98d2-e8a1ee438150": "inventory_transfers",
    "43bef636-30a4-4cb1-a13b-0cb5a4717b92": "inventory_transfer_lines",
    "d7ff6694-f1ef-419f-8ae2-55527a02e95f": "inventory_write_offs",
    "5ea52bc4-90ae-4e4a-aec4-ef1224b279ad": "journal_entries",
    "5e1468b4-8c7e-431a-837d-6e90384a3f4a": "journal_entry_lines",
    "dea4f923-c498-4504-b3ef-30be3c33175e": "inter_account_transfers",
    "a3b1d610-b5e8-4f17-8e97-e53e69b78bb5": "bank_reconciliations",
    "dadb7f95-a5dd-45c0-945d-6ad4ee28776e": "employees",
    "00082353-9fca-4ab4-91ae-20505479cbda": "fixed_assets",
    "94d5307e-4332-4545-ab1e-1528c9032b7d": "intangible_assets",
    "a8f95068-fc73-43f7-aabb-fd868e506b51": "investments",
    "b9c4cd62-7569-44f0-bc62-9df3007a6a5c": "capital_accounts",
    "e495f4e8-5fad-48ac-8a66-f35049ac4ef3": "special_accounts",
    "efc4f2cc-acf0-4815-a9a8-13bae00c6167": "inventory_kits",
    "da996523-e77e-493c-b134-31c6c6ccae4a": "production_orders",
    "1d103fa7-6fc1-4951-811e-972968b842cc": "payslips",
    "02572e0c-0167-4dbd-a392-08d8f67f3fe4": "expense_claims",
    "75cdc055-6dec-4381-bc40-b670366e6abc": "depreciation_entries",
    "d33519a3-e8e0-4556-9833-b744a58dd2f7": "amortization_entries",
    "6bfb652c-11cb-46fa-9e5a-c5950ccbae15": "billable_time",
    "8f7510d9-a92d-4b4c-9421-fd745e198b3c": "withholding_tax_receipts",
    "5d6fae1e-ff34-4870-80e9-8a755842d46e": "folders",
    "2306a5cc-4140-4ff1-92c7-5ceba32c170d": "expense_claim_lines",
    "300d0043-fd85-405a-aee5-eaf2da7bd7fa": "depreciation_lines",
    "b93f5bc7-99ae-4a4b-afc7-b7715bdfca45": "amortization_lines",
}
TABS = {
    "bank_and_cash_accounts",
    "receipts",
    "payments",
    "inter_account_transfers",
    "bank_reconciliations",
    "customers",
    "sales_quotes",
    "sales_orders",
    "sales_invoices",
    "credit_notes",
    "debit_notes",
    "suppliers",
    "purchase_quotes",
    "purchase_orders",
    "purchase_invoices",
    "inventory_items",
    "projects",
    "goods_receipts",
    "delivery_notes",
    "inventory_transfers",
    "inventory_write_offs",
    "production_orders",
}
FIELD_TARGETS = {value: key for key, value in TARGETS.items()}
EXTENDED_SOURCE = {
    "project": "projects",
    "bank_or_cash_account": "bank_and_cash_accounts",
    "sales_quote": "sales_quotes",
    "purchase_quote": "purchase_quotes",
    "sales_order": "sales_orders",
    "purchase_order": "purchase_orders",
    "sales_invoice": "sales_invoices",
    "purchase_invoice": "purchase_invoices",
    "credit_note": "credit_notes",
    "debit_note": "debit_notes",
    "receipt": "receipts",
    "payment": "payments",
    "goods_receipt": "goods_receipts",
    "delivery_note": "delivery_notes",
    "inventory_transfer": "inventory_transfers",
    "inventory_write_off": "inventory_write_offs",
    "journal_entry": "journal_entries",
    "inter_account_transfer": "inter_account_transfers",
    "bank_reconciliation": "bank_reconciliations",
    "employee": "employees",
    "fixed_asset": "fixed_assets",
    "intangible_asset": "intangible_assets",
    "investment": "investments",
    "capital_account": "capital_accounts",
    "special_account": "special_accounts",
    "inventory_kit": "inventory_kits",
    "production_order": "production_orders",
    "payslip": "payslips",
    "expense_claim": "expense_claims",
    "depreciation_entry": "depreciation_entries",
    "amortization_entry": "amortization_entries",
    "billable_time": "billable_time",
    "withholding_tax_receipt": "withholding_tax_receipts",
    "folder": "folders",
}


def values(data: dict[str, Any]) -> dict[str, Any]:
    result = {v["key"]: v["value"] for v in data.get("custom_fields") or []}
    modern = data.get("custom_fields2") or {}
    for entries in modern.values():
        if entries:
            result.update({v["key"]: v["value"] for v in entries})
    return result


class MetadataLoader(CatalogLoader):
    def load_metadata(self) -> None:
        definitions: dict[tuple[str, str], CustomFieldDefinition] = {}
        for row in self.of_type(*FIELD_TYPES):
            data, key = self.data(row), str(row.source_object_id)
            kind = FIELD_TYPES[row.source_type]
            if row.source_type in ("custom_field", "text_custom_field"):
                styles = {
                    "single_line_text": "text",
                    "paragraph_text": "paragraph",
                    "qr_code": "qr_code",
                    "image": "image",
                    "dropdown_list": "select",
                    "date": "date",
                    "number": "number",
                }
                kind = styles.get(data["type"])
            if not kind or not data.get("placement"):
                raise MigrationError(f"Campo personalizado sin equivalencia operativa: {key}")
            options: list[str] = []
            if kind == "select":
                options = [
                    option.strip()
                    for option in (data.get("options_for_dropdown_list") or "").splitlines()
                    if option.strip()
                ]
            elif kind == "multi_select":
                options = [option["value"] for option in data.get("options") or []]
            for placement in data["placement"]:
                resource = PLACEMENTS.get(placement)
                if not resource:
                    raise MigrationError(f"Campo personalizado con destino no disponible: {key}")
                target = persisted(
                    CustomFieldDefinition,
                    id=uuid5(self.business.pk, f"custom-field:{key}:{resource}"),
                    business=self.business,
                    name=data["name"],
                    code=f"legacy_{key.replace('-', '')}",
                    resource=resource,
                    field_type=kind,
                    options=options,
                    is_active=not data.get("inactive", False),
                    description=data.get("description") or "",
                    position=data.get("position") or 0,
                    display_on_view=bool(data.get("display_on_view")),
                    show_at_top=bool(data.get("show_at_the_top")),
                    exclude_from_copying=bool(data.get("exclude_from_copying_or_cloning")),
                    locked_for_manual_editing=bool(data.get("locked_for_manual_editing")),
                )
                definitions[(key, resource)] = target
                if not row.destination_id:
                    self.link(row, target)
        for row in self.rows.values():
            data = row.payload["data"] or {}
            field_values = values(data)
            if not field_values:
                continue
            resource = FIELD_TARGETS.get(row.source_type)
            if not resource:
                if row.source_type in EXTENDED_SOURCE:
                    continue
                raise MigrationError(f"Valores personalizados sin destino: {row.source_object_id}")
            for source_key, value in field_values.items():
                definition = definitions.get((source_key, resource))
                if not definition:
                    raise MigrationError(f"Definición de campo personalizado sin resolver: {source_key}")
                if value is None or definition.field_type == "image":
                    continue
                if definition.field_type == "date" and isinstance(value, str):
                    value = value[:10]
                persisted(
                    CustomFieldValue,
                    business=self.business,
                    definition=definition,
                    value=normalize_value(definition, value),
                    **{row.source_type + "_id": row.destination_id},
                )
        self.load_permissions()
        self.load_reports()
        for row in self.rows.values():
            if row.source_type == "business_details":
                data = self.data(row)
                settings = BusinessSettings.objects.get(business=self.business)
                settings.legal_name = data.get("name") or ""
                settings.billing_address = data.get("address") or ""
                settings.save(update_fields=["legal_name", "billing_address", "updated_at"])
                self.link(row, settings)

    def load_extended_fields(self) -> None:
        from base64 import b64encode
        from io import BytesIO

        from django.apps import apps
        from PIL import Image

        from apps.attachments.models import Attachment

        definitions = {
            (field.code, field.resource): field
            for field in CustomFieldDefinition.objects.filter(business=self.business)
        }

        def convert(definition, value):
            if definition.field_type == "date" and isinstance(value, str):
                value = value[:10]
            if definition.field_type == "image":
                media = (
                    Attachment.objects.filter(business=self.business, legacy_id=value)
                    .select_related("file")
                    .first()
                )
                if not media:
                    raise MigrationError("Imagen personalizada histórica sin archivo.")
                raw = bytes(media.file.content)
                formats = {"PNG": "png", "JPEG": "jpeg", "GIF": "gif", "WEBP": "webp"}
                try:
                    with Image.open(BytesIO(raw), formats=list(formats)) as image:
                        mime = formats.get(image.format or "")
                except (OSError, Image.DecompressionBombError, SyntaxError) as exc:
                    raise MigrationError("Imagen personalizada histórica inválida.") from exc
                if not mime:
                    raise MigrationError("Formato de imagen personalizada sin equivalencia.")
                value = f"data:image/{mime};base64," + b64encode(raw).decode()
            return normalize_value(definition, value)

        def store(resource, key, field_values):
            if not field_values:
                return
            record = None
            for source_key, value in field_values.items():
                if value is None:
                    continue
                definition = definitions.get(("legacy_" + source_key.replace("-", ""), resource))
                if not definition:
                    raise MigrationError(f"Definición de campo personalizada sin resolver: {source_key}")
                if resource in TARGETS:
                    if definition.field_type == "image":
                        persisted(
                            CustomFieldValue,
                            business=self.business,
                            definition=definition,
                            value=convert(definition, value),
                            **{TARGETS[resource] + "_id": key},
                        )
                else:
                    if record is None:
                        record = ExtendedFieldRecord.objects.create(
                            business=self.business, resource=resource, record_id=key
                        )
                    persisted(
                        ExtendedFieldValue,
                        business=self.business,
                        record=record,
                        definition=definition,
                        value=convert(definition, value),
                    )

        for row in self.rows.values():
            data = row.payload["data"] or {}
            resource = MODEL_RESOURCES.get(row.destination_model) or FIELD_TARGETS.get(row.source_type)
            if resource and row.destination_id:
                store(resource, row.destination_id, values(data))
            source_lines = data.get("lines") or []
            if any(values(line) for line in source_lines):
                if not row.destination_model or not row.destination_id:
                    raise MigrationError("Partida personalizada sin documento de destino.")
                entity = apps.get_model(row.destination_model)._default_manager.get(
                    business=self.business, pk=row.destination_id
                )
                if not hasattr(entity, "lines"):
                    raise MigrationError("Partida personalizada sin equivalencia.")
                target_lines = list(entity.regular_lines if row.source_type == "purchase_invoice" else entity.lines.all().order_by("position"))
                if row.source_type in ("sales_invoice", "sales_quote", "sales_order"):
                    selected = []
                    index = 0
                    for original in source_lines:
                        if index >= len(target_lines):
                            raise MigrationError("Partida personalizada sin línea comercial.")
                        selected.append(target_lines[index])
                        item = self.rows.get(original.get("item"))
                        index += 1
                        if item and item.source_type == "inventory_kit":
                            index += len({part["inventory_item"] for part in self.data(item).get("bill_of_materials") or []})
                    if index != len(target_lines):
                        raise MigrationError("Correspondencia de componentes de kit inválida.")
                    target_lines = selected
                if len(target_lines) != len(source_lines):
                    raise MigrationError("Partidas personalizadas sin correspondencia individual.")
                line_resource = MODEL_RESOURCES.get(entity.lines.model._meta.label_lower)
                if not line_resource:
                    raise MigrationError("Tipo de partida personalizada pendiente.")
                for source_line, target_line in zip(source_lines, target_lines, strict=True):
                    store(line_resource, target_line.pk, values(source_line))

    def load_reports(self) -> None:
        for row in self.of_type(*REPORTS):
            data, key = self.data(row), str(row.source_object_id)
            report = REPORTS[row.source_type]
            periods = data.get("periods") or []
            if data.get("accounting_method") != "accrual_basis" or len(periods) > (
                1 if report == "trial_balance" else 2
            ):
                raise MigrationError(f"Informe histórico fuera de la cobertura: {key}")
            filters = {}
            for index, period in enumerate(periods):
                prefix = "comparison_" if index else ""
                filters[prefix + "date_to"] = day(
                    period["date"] if report == "balance_sheet" else period["to_date"]
                ).isoformat()
                if report != "balance_sheet":
                    filters[prefix + "date_from"] = day(period["from_date"]).isoformat()
                if period.get("division"):
                    division = self.ref(period["division"], Division)
                    assert division
                    if index and filters.get("division_id") != str(division.pk):
                        raise MigrationError(f"Divisiones comparativas no equivalentes: {key}")
                    filters["division_id"] = str(division.pk)
                elif index and "division_id" in filters:
                    raise MigrationError(f"Divisiones comparativas no equivalentes: {key}")
            verify_preset(report, filters, self.business)
            title = data.get("title") or report
            if SavedReport.objects.filter(business=self.business, owner=self.actor, name=title).exists():
                title = f"{title[:88]} ({key})"
            target = persisted(
                SavedReport,
                id=self.destination_id(SavedReport, key),
                business=self.business,
                owner=self.actor,
                name=title,
                report=report,
                filters=filters,
            )
            self.link(row, target)

    def load_permissions(self) -> None:
        for row in self.of_type("user_permissions"):
            data = self.data(row)
            username = data["username"]
            if data["access_type"] != "full_access":
                raise MigrationError(
                    f"Permisos personalizados requieren homologación: {row.source_object_id}"
                )
            if not username or User.objects.filter(username=username).exists():
                raise MigrationError(
                    f"Identidad de origen requiere asociación explícita: {row.source_object_id}"
                )
            user = User.objects.create_user(username=username, password=None, is_active=False)
            membership = BusinessMembership.objects.create(business=self.business, user=user, role=Role.OWNER)
            self.link(row, membership)

    def apply_modules(self) -> None:
        for row in self.rows.values():
            if row.source_type != "tabs":
                continue
            data = self.data(row)
            for module in TABS:
                BusinessModule.objects.filter(business=self.business, code=module).update(
                    enabled=bool(data.get(module))
                )
