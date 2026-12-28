"""Seed only the isolated qualification database with deterministic synthetic data."""

import argparse
import json
import os
from datetime import date
from decimal import Decimal
from pathlib import Path

import django

django.setup()

from django.conf import settings  # noqa: E402
from django.core.management import call_command  # noqa: E402
from django.db import transaction  # noqa: E402
from django.test.utils import override_settings  # noqa: E402

from apps.bank_and_cash_accounts.models import BankAccount  # noqa: E402
from apps.businesses.models import Business, BusinessMembership, MembershipModule, Role  # noqa: E402
from apps.businesses.services import create_business  # noqa: E402
from apps.common.cash_services import PAYMENT, RECEIPT, post_cash, save_cash  # noqa: E402
from apps.common.document_services import PURCHASE_INVOICE, SALES_INVOICE, post_invoice, save_commercial  # noqa: E402
from apps.currencies.services import ensure_base_currency  # noqa: E402
from apps.customers.models import Customer  # noqa: E402
from apps.inventory_items.models import InventoryItem  # noqa: E402
from apps.ledger.models import Account, AccountGroup, AccountingPeriod  # noqa: E402
from apps.non_inventory_items.models import NonInventoryItem  # noqa: E402
from apps.suppliers.models import Supplier  # noqa: E402
from apps.taxes.models import TaxCode  # noqa: E402
from apps.taxes.services import publish_rate  # noqa: E402
from apps.users.models import User  # noqa: E402


def seed(reference: Path, database: str, customers: int, cycles: int) -> dict:
    if settings.DATABASES["default"]["NAME"] != database or not database.startswith(
        ("exoticmanager_staging", "exoticmanager_qualification", "exoticmanager_phase6")
    ):
        raise RuntimeError(
            "El dataset de calificación requiere una base de pruebas identificada explícitamente."
        )
    if Business.objects.exists():
        raise RuntimeError("Use una base de calificación vacía para reproducir los volúmenes.")
    password = os.environ["QUALIFICATION_PASSWORD"]
    if len(password) < 12 or customers < 100 or cycles < 4 or cycles > customers:
        raise ValueError("Contraseña o volumen inválido.")
    os.environ["EXOTIC_DEMO_PASSWORD"] = password
    # The original demo command is development-only. The scope override is confined to this seeding process.
    with override_settings(DEBUG=True):
        call_command("seed_reference_demo", snapshot=reference, verbosity=0)
    demo = User.objects.get(username="exotic_demo")
    admin = User.objects.create_superuser("phase6_admin", password=password)
    business = create_business(actor=demo, name="ExoticManager · Carga fase 6")
    viewer = User.objects.create_user("phase6_viewer", password=password)
    outsider = User.objects.create_user("phase6_outsider", password=password)
    outside = create_business(actor=outsider, name="ExoticManager · Empresa ajena")
    Customer.objects.create(business=outside, name="Cliente exclusivo ajeno", code="PRIVATE-P6")
    membership = BusinessMembership.objects.create(
        business=business, user=viewer, role=Role.VIEWER, all_modules=False
    )
    MembershipModule.objects.bulk_create(
        [
            MembershipModule(membership=membership, code=code, can_edit=False)
            for code in ("summary", "customers", "reports")
        ]
    )
    users = []
    # The same synthetic password hash is safe inside this disposable qualification fixture.
    # Each user receives a distinct session and membership.
    for index in range(20):
        user = User.objects.create(username=f"phase6_load_{index + 1:02d}", password=demo.password)
        users.append(user.username)
        BusinessMembership.objects.create(user=user, business=business, role=Role.EDITOR)
    today = date.today()
    with transaction.atomic():
        groups = {
            kind: AccountGroup.objects.create(business=business, code=code, name=name, kind=kind)
            for kind, code, name in [
                ("asset", "A", "Activo"),
                ("liability", "L", "Pasivo"),
                ("income", "I", "Ingreso"),
                ("expense", "E", "Gasto"),
            ]
        }
        accounts = {
            key: Account.objects.create(
                business=business, code=code, name=name, group=groups[group], role=role
            )
            for key, code, name, group, role in [
                ("ar", "1305", "Clientes", "asset", "receivable"),
                ("ap", "2205", "Proveedores", "liability", "payable"),
                ("cash", "1105", "Banco", "asset", "bank_cash"),
                ("tax", "2408", "IVA", "liability", "tax"),
                ("income", "4100", "Ingresos", "income", "general"),
                ("expense", "5100", "Gastos", "expense", "general"),
            ]
        }
        currency = ensure_base_currency(business)
        bank = BankAccount.objects.create(
            business=business,
            code="P6-BANK",
            name="Banco de calificación",
            account=accounts["cash"],
            currency=currency,
        )
        AccountingPeriod.objects.create(
            business=business,
            name=str(today.year),
            start_date=date(today.year, 1, 1),
            end_date=date(today.year, 12, 31),
        )
        tax = TaxCode.objects.create(business=business, name="IVA 19%", code="P6-IVA")
        publish_rate(
            business=business,
            actor=demo,
            tax_code=tax,
            effective_date=date(today.year, 1, 1),
            mode="standard",
            reverse_charge=False,
            components=[{"name": "IVA", "percentage": Decimal("19"), "account": accounts["tax"]}],
        )
        customer_rows = Customer.objects.bulk_create(
            [
                Customer(
                    business=business,
                    name=f"Cliente sintético {i:05d}",
                    code=f"P6-C-{i:05d}",
                    currency=currency,
                    control_account=accounts["ar"],
                    email=f"p6-{i}@example.invalid",
                )
                for i in range(customers)
            ],
            batch_size=500,
        )
        supplier_rows = Supplier.objects.bulk_create(
            [
                Supplier(
                    business=business,
                    name=f"Proveedor sintético {i:04d}",
                    code=f"P6-S-{i:04d}",
                    currency=currency,
                    control_account=accounts["ap"],
                )
                for i in range(500)
            ],
            batch_size=500,
        )
        items = NonInventoryItem.objects.bulk_create(
            [
                NonInventoryItem(
                    business=business,
                    name=f"Servicio sintético {i:04d}",
                    code=f"P6-I-{i:04d}",
                    sales_account=accounts["income"],
                    purchase_account=accounts["expense"],
                    tax_code=tax,
                    sales_price=Decimal("100"),
                    purchase_price=Decimal("80"),
                )
                for i in range(1000)
            ],
            batch_size=500,
        )
        InventoryItem.objects.bulk_create(
            [
                InventoryItem(
                    business=business, name=f"Producto sintético {i:04d}", item_code=f"P6-ST-{i:04d}"
                )
                for i in range(600)
            ],
            batch_size=500,
        )

    def invoice(index: int, sale: bool):
        spec = SALES_INVOICE if sale else PURCHASE_INVOICE
        party = customer_rows[index] if sale else supplier_rows[index % len(supplier_rows)]
        document = save_commercial(
            spec=spec,
            business=business,
            actor=demo,
            data={
                "party": party,
                "currency": currency,
                "document_date": today,
                "reference": f"P6-{'FV' if sale else 'FC'}-{index:04d}",
                "description": "Documento de calificación",
                "lines": [
                    {
                        "non_inventory_item": items[index % len(items)],
                        "quantity": Decimal("1"),
                        "unit_price": Decimal("100") if sale else Decimal("80"),
                    }
                ],
            },
        )
        return post_invoice(
            spec=spec, business=business, actor=demo, key=document.pk, version=document.version
        )

    sales = []
    for i in range(cycles):
        # The accounting history is created via the real domain services and database constraints.
        with transaction.atomic():
            sale = invoice(i, True)
            sales.append(sale)
            purchase = invoice(i, False)
            spec = RECEIPT if i % 2 == 0 else PAYMENT
            source = sale if i % 2 == 0 else purchase
            cash = save_cash(
                spec=spec,
                business=business,
                actor=demo,
                data={
                    "party": source.party,
                    "currency": currency,
                    "document_date": today,
                    "bank_account": bank,
                    "reference": f"P6-{'RC' if i % 2 == 0 else 'PG'}-{i:04d}",
                    "allocations": [
                        {"invoice": source, "amount": Decimal("50"), "invoice_amount": Decimal("50")}
                    ],
                    "lines": [],
                },
            )
            post_cash(spec=spec, business=business, actor=demo, key=cash.pk, version=cash.version)
    return {
        "business_id": str(business.pk),
        "outside_business_id": str(outside.pk),
        "admin": admin.username,
        "viewer": viewer.username,
        "outsider": outsider.username,
        "users": users,
        "customer_id": str(customer_rows[0].pk),
        "customer_code": customer_rows[0].code,
        "supplier_id": str(supplier_rows[0].pk),
        "service_id": str(items[0].pk),
        "inventory_code": "P6-ST-0000",
        "invoice_id": str(sales[0].pk),
        "currency_id": str(currency.pk),
        "revenue_id": str(accounts["income"].pk),
        "bank_id": str(bank.pk),
        "date": today.isoformat(),
        "counts": {
            "customers": customers,
            "suppliers": 500,
            "non_inventory_items": 1000,
            "inventory_items": 600,
            "posting_count": cycles * 3,
        },
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference", type=Path, required=True)
    parser.add_argument("--database", required=True)
    parser.add_argument("--customers", type=int, default=5000)
    parser.add_argument("--cycles", type=int, default=120)
    args = parser.parse_args()
    print(json.dumps(seed(args.reference, args.database, args.customers, args.cycles)))
