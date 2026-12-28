import json
from typing import Any

from django.apps import apps
from django.core.management.base import BaseCommand, CommandError
from django.db import connection

from apps.businesses.models import Business
from apps.investments.services import investment_balance
from apps.specialized.asset_services import balances
from apps.specialized.models import DimensionAllocation, SpecializedSource
from apps.specialized.party_services import party_balance
from apps.specialized.registry import DIMENSIONS
from apps.specialized.subledger_services import balance as subledger_balance


class Command(BaseCommand):
    help = "Verifica fuentes especializadas, dimensiones y valor de activos."

    def handle(self, *args: Any, **options: Any) -> None:
        data = []
        for business in Business.objects.all():
            sources = SpecializedSource.objects.filter(business=business)
            with connection.cursor() as cursor:
                for item in sources.iterator():
                    cursor.execute("SELECT exotic_source_consistency(%s)", [item.source_id])
            dimensions = DimensionAllocation.objects.filter(business=business)
            for key, model in DIMENSIONS.items():
                try:
                    entity = apps.get_model(model)
                except LookupError:
                    continue
                for object_id in dimensions.filter(kind=key).values_list("object_id", flat=True).distinct():
                    if not entity._default_manager.filter(business=business, pk=object_id).exists():
                        raise CommandError(f"Dimensión especializada huérfana: {object_id}.")
            assets = []
            for label in ("fixed_assets.FixedAsset", "intangible_assets.IntangibleAsset"):
                for asset in apps.get_model(label)._default_manager.filter(business=business):
                    value = balances(asset)
                    if value["cost_base"] < 0 or value["accumulated_base"] < 0 or value["carrying_base"] < 0:
                        raise CommandError(f"Valor de activo inválido: {asset.pk}.")
                    assets.append(
                        {"id": str(asset.pk), **{key: str(amount) for key, amount in value.items()}}
                    )
            parties = []
            for label in ("employees.Employee", "expense_claims.ExpenseClaimsPayer"):
                for party in apps.get_model(label)._default_manager.filter(business=business):
                    value = party_balance(party)
                    parties.append(
                        {"id": str(party.pk), **{key: str(amount) for key, amount in value.items()}}
                    )
            investments = []
            for investment in apps.get_model("investments.Investment")._default_manager.filter(
                business=business
            ):
                value = investment_balance(investment)
                if value["quantity"] < 0 or value["cost_base"] < 0 or value["carrying_base"] < 0:
                    raise CommandError(f"Valor de inversión inválido: {investment.pk}.")
                investments.append(
                    {"id": str(investment.pk), **{key: str(amount) for key, amount in value.items()}}
                )
            subledgers = []
            for label in ("capital_accounts.CapitalAccount", "special_accounts.SpecialAccount"):
                for subledger in apps.get_model(label)._default_manager.filter(business=business):
                    value = subledger_balance(subledger)
                    subledgers.append(
                        {"id": str(subledger.pk), **{key: str(amount) for key, amount in value.items()}}
                    )
            data.append(
                {
                    "business_id": str(business.pk),
                    "sources": sources.count(),
                    "dimensions": dimensions.count(),
                    "assets": assets,
                    "parties": parties,
                    "investments": investments,
                    "subledgers": subledgers,
                }
            )
        self.stdout.write(json.dumps({"businesses": data}))
