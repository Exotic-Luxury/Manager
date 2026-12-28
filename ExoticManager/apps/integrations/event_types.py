"""Externally supported event types. Internal operational notifications stay internal."""

ORDER_ACTIONS = ("created", "updated", "status_changed", "cancelled", "deleted")
ACCOUNTING_ACTIONS = ("created", "updated", "posted", "reversed", "deleted", "balance_changed")
EVENT_GROUPS = (
    ("customer", "customers", ("created", "updated", "archived", "deleted")),
    ("purchase_order", "purchase_orders", ORDER_ACTIONS),
    ("sales_order", "sales_orders", ORDER_ACTIONS),
    ("sales_quote", "sales_quotes", ORDER_ACTIONS),
    ("purchase_quote", "purchase_quotes", ORDER_ACTIONS),
    ("sales_invoice", "sales_invoices", ACCOUNTING_ACTIONS),
    ("purchase_invoice", "purchase_invoices", ACCOUNTING_ACTIONS),
    ("payment", "payments", ACCOUNTING_ACTIONS),
    ("receipt", "receipts", ACCOUNTING_ACTIONS),
    ("credit_note", "credit_notes", ACCOUNTING_ACTIONS),
    ("debit_note", "debit_notes", ACCOUNTING_ACTIONS),
)

PUBLIC_EVENT_RESOURCES = {
    f"{prefix}_{action}": resource for prefix, resource, actions in EVENT_GROUPS for action in actions
}
PUBLIC_EVENT_TYPES = tuple(PUBLIC_EVENT_RESOURCES)
