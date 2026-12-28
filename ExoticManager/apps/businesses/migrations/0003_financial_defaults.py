from django.db import migrations

CURRENCIES = {
    "COP": ("Peso colombiano", 2), "USD": ("Dólar estadounidense", 2), "EUR": ("Euro", 2),
    "MXN": ("Peso mexicano", 2), "PEN": ("Sol peruano", 2), "CLP": ("Peso chileno", 0),
    "ARS": ("Peso argentino", 2), "BRL": ("Real brasileño", 2), "GBP": ("Libra esterlina", 2),
    "JPY": ("Yen japonés", 0), "CAD": ("Dólar canadiense", 2), "CHF": ("Franco suizo", 2),
    "BHD": ("Dinar bareiní", 3), "KWD": ("Dinar kuwaití", 3),
}
MODULES = ("audit", "ledger", "journal_entries", "opening_balances", "currencies", "taxes", "divisions",
           "bank_and_cash_accounts", "custom_fields", "business_settings")
SEQUENCES = {"journal_entry": "AS-", "opening_balance": "SI-", "reversal": "RV-"}


def initialize(apps, schema_editor):
    alias = schema_editor.connection.alias
    currency = apps.get_model("currencies", "Currency").objects.using(alias)
    company_currency = apps.get_model("currencies", "BusinessCurrency").objects.using(alias)
    module = apps.get_model("businesses", "BusinessModule").objects.using(alias)
    sequence = apps.get_model("ledger", "DocumentSequence").objects.using(alias)
    settings = apps.get_model("business_settings", "BusinessSettings").objects.using(alias)
    for code, (name, precision) in CURRENCIES.items():
        currency.get_or_create(code=code, defaults={"name": name, "decimal_places": precision})
    for business in apps.get_model("businesses", "Business").objects.using(alias).iterator():
        currency.get_or_create(code=business.currency_code, defaults={"name": business.currency_code, "decimal_places": 2})
        company_currency.get_or_create(business_id=business.pk, currency_id=business.currency_code)
        for code in MODULES:
            module.get_or_create(business_id=business.pk, code=code, defaults={"enabled": True})
        for kind, prefix in SEQUENCES.items():
            sequence.get_or_create(business_id=business.pk, kind=kind, defaults={"prefix": prefix})
        settings.get_or_create(business_id=business.pk)


class Migration(migrations.Migration):
    dependencies = [
        ("businesses", "0002_initial"),
        ("ledger", "0002_integrity"),
        ("business_settings", "0001_initial"),
    ]
    operations = [migrations.RunPython(initialize, migrations.RunPython.noop)]
