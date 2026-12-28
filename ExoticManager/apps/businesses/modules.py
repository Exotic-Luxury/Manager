from dataclasses import dataclass


@dataclass(frozen=True)
class Module:
    code: str
    label: str
    group: str
    writable: bool = False
    owner_only: bool = False
    superuser_only: bool = False


MODULES = (
    Module("summary", "Resumen", "General"),
    Module("audit", "Historial", "General"),
    Module("folders", "Carpetas", "General", True),
    Module("support", "Soporte interno", "General", True),
    Module("attachments", "Adjuntos", "General", True),
    Module("projects", "Proyectos", "General", True),
    Module("customers", "Clientes", "Ventas", True),
    Module("sales_quotes", "Cotizaciones de venta", "Ventas", True),
    Module("sales_orders", "Órdenes de venta", "Ventas", True),
    Module("sales_invoices", "Facturas de venta", "Ventas", True),
    Module("late_payment_fees", "Recargos por mora", "Ventas", True),
    Module("billable_time", "Tiempo facturable", "Ventas", True),
    Module("withholding_tax_receipts", "Recibos de retención", "Ventas", True),
    Module("credit_notes", "Notas de crédito", "Ventas", True),
    Module("suppliers", "Proveedores", "Compras", True),
    Module("purchase_quotes", "Cotizaciones de compra", "Compras", True),
    Module("purchase_orders", "Órdenes de compra", "Compras", True),
    Module("purchase_invoices", "Facturas de compra", "Compras", True),
    Module("debit_notes", "Notas de débito", "Compras", True),
    Module("inventory_locations", "Almacenes y existencias", "Inventario", True),
    Module("goods_receipts", "Recepciones de mercancía", "Inventario", True),
    Module("delivery_notes", "Entregas de mercancía", "Inventario", True),
    Module("inventory_write_offs", "Bajas de inventario", "Inventario", True),
    Module("inventory_transfers", "Traslados de inventario", "Inventario", True),
    Module("inventory_items", "Productos de inventario", "Inventario", True),
    Module("inventory_kits", "Kits de inventario", "Inventario", True),
    Module("production_orders", "Órdenes de producción", "Inventario", True),
    Module("non_inventory_items", "Productos y servicios", "Inventario", True),
    Module("bank_and_cash_accounts", "Bancos y caja", "Tesorería", True),
    Module("receipts", "Recibos", "Tesorería", True),
    Module("payments", "Pagos", "Tesorería", True),
    Module("inter_account_transfers", "Transferencias entre cuentas", "Tesorería", True),
    Module("bank_reconciliations", "Conciliaciones bancarias", "Tesorería", True),
    Module("fixed_assets", "Activos fijos", "Activos", True),
    Module("depreciation_entries", "Depreciaciones", "Activos", True),
    Module("intangible_assets", "Activos intangibles", "Activos", True),
    Module("amortization_entries", "Amortizaciones", "Activos", True),
    Module("investments", "Inversiones", "Activos", True),
    Module("capital_accounts", "Cuentas de capital", "Contabilidad", True),
    Module("special_accounts", "Cuentas especiales", "Contabilidad", True),
    Module("employees", "Empleados", "Personal", True),
    Module("payslips", "Nómina", "Personal", True),
    Module("expense_claims", "Reclamaciones de gastos", "Personal", True),
    Module("ledger", "Plan de cuentas y libro mayor", "Contabilidad", True),
    Module("journal_entries", "Asientos contables", "Contabilidad", True),
    Module("opening_balances", "Saldos iniciales", "Contabilidad", True),
    Module("reports", "Informes financieros", "Contabilidad", True),
    Module("currencies", "Monedas y tasas de cambio", "Configuración", True),
    Module("taxes", "Impuestos", "Configuración", True),
    Module("divisions", "Divisiones", "Configuración", True),
    Module("custom_fields", "Campos personalizados", "Configuración", True),
    Module("business_settings", "Preferencias de empresa", "Configuración", True),
    Module("bank_rules", "Reglas bancarias", "Tesorería", True),
    Module("emails", "Correo", "Configuración", True),
    Module("recurring_transactions", "Transacciones recurrentes", "Configuración", True),
    Module("customer_portals", "Portales de clientes", "Configuración", True, True),
    Module("extensions", "Extensiones", "Configuración", True, True),
    Module("document_templates", "Plantillas y pie de página", "Configuración", True),
    Module("backups", "Copias y recuperación", "Configuración", True, True, True),
    Module("integrations", "Integraciones y webhooks", "Configuración", True, True),
)
MODULE_BY_CODE = {module.code: module for module in MODULES}
