from django.db import transaction

from apps.business_settings.models import BusinessSettings
from apps.businesses.models import Business, BusinessMembership, BusinessModule, Role
from apps.businesses.modules import MODULES
from apps.currencies.services import ensure_base_currency
from apps.integrations.models import WebhookSettings
from apps.ledger.services import ensure_sequences
from apps.users.models import User


def ensure_modules(business: Business) -> None:
    BusinessModule.objects.bulk_create(
        [BusinessModule(business=business, code=module.code) for module in MODULES],
        ignore_conflicts=True,
    )


def initialize_business(business: Business) -> None:
    ensure_modules(business)
    ensure_base_currency(business)
    ensure_sequences(business)
    BusinessSettings.objects.get_or_create(business=business)
    WebhookSettings.objects.get_or_create(business=business)


@transaction.atomic
def create_business(*, actor: User, name: str, currency_code: str = "COP") -> Business:
    business = Business.objects.create(name=name, currency_code=currency_code)
    initialize_business(business)
    BusinessMembership.objects.create(business=business, user=actor, role=Role.OWNER)
    return business
