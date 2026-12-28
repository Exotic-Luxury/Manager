"""Historical fixed/intangible registers and per-asset accounting dimensions."""

from typing import Any
from uuid import UUID, uuid5

from apps.amortization_entries.models import AmortizationEntry, AmortizationLine
from apps.depreciation_entries.models import DepreciationEntry, DepreciationLine
from apps.divisions.models import Division
from apps.fixed_assets.models import AssetDisposal, FixedAsset
from apps.intangible_assets.models import IntangibleAsset, IntangibleDisposal
from apps.ledger.models import PostingLine
from apps.legacy_import.catalogs import CatalogLoader, day, persisted
from apps.legacy_import.dataset import MigrationError, amount
from apps.specialized.asset_services import balances, dispose, periodic_expense
from apps.specialized.models import DimensionAllocation

ASSET_TYPES: dict[str, Any] = {"fixed_asset": FixedAsset, "intangible_asset": IntangibleAsset}
ASSET_DOCUMENTS: dict[str, tuple[Any, Any, Any, str]] = {
    "depreciation_entry": (DepreciationEntry, DepreciationLine, FixedAsset, "fixed_asset"),
    "amortization_entry": (AmortizationEntry, AmortizationLine, IntangibleAsset, "intangible_asset"),
}


def disposal_id(asset_id: UUID) -> UUID:
    return uuid5(asset_id, "manager-historical-disposal")


def disposal_date(row: Any) -> Any:
    data = row.payload["data"]
    flag = "disposed_fixed_asset" if row.source_type == "fixed_asset" else "disposed_intangible_asset"
    return day(data["disposal_date"]) if data.get(flag) and data.get("disposal_date") else None


class AssetLoader(CatalogLoader):
    def default_account(self, kind: str):
        key = next((key for key, info in self.account_info.items() if info["type"] == kind), None)
        if key is None:
            raise MigrationError(f"Cuenta de control de activo no disponible: {kind}")
        return self.accounts[key]

    def load_assets(self) -> None:
        self.restore_mappings()
        for row in self.of_type(*ASSET_TYPES):
            data = self.data(row)
            key = str(row.source_object_id)
            fixed = row.source_type == "fixed_asset"
            model = ASSET_TYPES[row.source_type]
            cost_override = data.get(
                "control_account_for_fixed_assets" if fixed else "control_account_for_intangible_assets"
            )
            acc_override = data.get(
                "control_account_for_fixed_assets_accumulated_depreciation"
                if fixed
                else "control_account_for_intangible_assets_accumulated_amortization"
            )
            expense_override = (
                data.get(
                    "custom_depreciation_expense_account_selection"
                    if fixed
                    else "custom_amortization_expense_account_selection"
                )
                if data.get(
                    "custom_depreciation_expense_account" if fixed else "custom_amortization_expense_account"
                )
                else None
            )
            disposal_override = data.get("custom_expense_account_for_disposal")
            asset = persisted(
                model,
                id=self.destination_id(model, key),
                business=self.business,
                item_code=data.get("item_code") or "",
                name=data.get("item_name") or key,
                description=data.get("description") or "",
                cost_account=self.accounts[cost_override]
                if cost_override
                else self.default_account(
                    "balance_sheet_fixed_assets_at_cost_account"
                    if fixed
                    else "balance_sheet_intangible_assets_at_cost_account"
                ),
                accumulated_account=self.accounts[acc_override]
                if acc_override
                else self.default_account(
                    "balance_sheet_fixed_assets_accumulated_depreciation_account"
                    if fixed
                    else "balance_sheet_intangible_assets_accumulated_amortization_account"
                ),
                expense_account=self.accounts[expense_override]
                if expense_override
                else self.default_account(
                    "profit_and_loss_statement_account_fixed_asset_depreciation"
                    if fixed
                    else "profit_and_loss_statement_account_intangible_assets_amortization"
                ),
                disposal_account=self.accounts[disposal_override]
                if disposal_override
                else self.default_account(
                    "profit_and_loss_statement_account_fixed_asset_loss_on_disposal"
                    if fixed
                    else "profit_and_loss_statement_account_intangible_assets_gains_loss_on_disposal"
                ),
                annual_rate=amount(data.get("depreciation_rate" if fixed else "amortization_rate")),
                method="declining" if fixed else "straight_line",
                division=self.ref(data.get("division"), Division),
            )
            self.link(row, asset)

    def load_disposal(self, row) -> None:
        fixed = row.source_type == "fixed_asset"
        asset = self.ref(str(row.source_object_id), ASSET_TYPES[row.source_type])
        assert asset is not None
        date = disposal_date(row)
        if date is None:
            return
        value = balances(asset, date)
        if value["cost_base"] == 0 and value["accumulated_base"] == 0:
            return
        model = AssetDisposal if fixed else IntangibleDisposal
        document = persisted(model, id=disposal_id(asset.pk), business=self.business, asset=asset,
            reference=f"BAJA-{asset.item_code or asset.pk}"[:255], document_date=date,
            description="Baja histórica de ManagerServer")
        dispose(document, self.actor, "fixed_asset_disposal" if fixed else "intangible_asset_disposal")

    def load_periodic(self, row) -> None:
        model, line_model, asset_model, field = ASSET_DOCUMENTS[row.source_type]
        data = self.data(row)
        key = str(row.source_object_id)
        document = persisted(
            model,
            id=self.destination_id(model, key),
            business=self.business,
            document_date=day(data["date"]),
            reference=data.get("reference") or "",
            description=data.get("description") or "",
        )
        for index, line in enumerate(data.get("lines") or [], 1):
            asset = self.ref(line.get(field), asset_model)
            if asset is None:
                raise MigrationError("Partida histórica de depreciación sin activo.")
            persisted(
                line_model,
                business=self.business,
                document=document,
                position=index,
                asset=asset,
                amount_base=amount(line["amount"]),
                division=self.ref(line.get("division"), Division),
            )
        periodic_expense(document, self.actor, row.source_type)
        self.link(row, document)


def attach_asset_dimensions(loader: Any, row: Any) -> None:
    source = loader.lines.get(str(row.source_object_id), [])
    dimensional = [line for line in source if line.get("fixed_asset_id") or line.get("intangible_asset_id")]
    if not dimensional:
        return
    posted = list(
        PostingLine.objects.filter(business=loader.business, posting__source__document_id=row.destination_id)
        .select_related("posting")
        .order_by("position", "id")
    )
    used = set()
    for line in dimensional:
        base = amount(line["base_amount"])
        if not base:
            continue
        kind = "fixed_asset" if line.get("fixed_asset_id") else "intangible_asset"
        model = ASSET_TYPES[kind]
        asset = loader.ref(line[kind + "_id"], model)
        account = loader.source_account(line)
        division = loader.ref(line.get("division_id"), Division)
        if asset is None:
            raise MigrationError("Partida de activo sin registro de destino.")
        target = next(
            (
                candidate
                for candidate in posted
                if candidate.pk not in used
                and candidate.account_id == account.pk
                and candidate.posting.effective_date == day(line["date"])
                and candidate.debit_base - candidate.credit_base == base
                and candidate.division_id == (division.pk if division else None)
            ),
            None,
        )
        if target is None:
            raise MigrationError("Dimensión histórica de activo sin partida equivalente.")
        used.add(target.pk)
        DimensionAllocation.objects.create(
            business=loader.business, posting_line=target, kind=kind, object_id=asset.pk
        )
