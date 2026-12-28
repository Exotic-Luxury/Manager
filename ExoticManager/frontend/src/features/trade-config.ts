export const config = {
  sales_quotes: { singular: 'cotización de venta', party: 'Cliente', partyResource: 'customers' },
  purchase_quotes: { singular: 'cotización de compra', party: 'Proveedor', partyResource: 'suppliers' },
  sales_orders: { singular: 'orden de venta', party: 'Cliente', partyResource: 'customers' },
  purchase_orders: { singular: 'orden de compra', party: 'Proveedor', partyResource: 'suppliers' },
  purchase_invoices: { singular: 'factura de compra', party: 'Proveedor', partyResource: 'suppliers' },
  sales_invoices: { singular: 'factura de venta', party: 'Cliente', partyResource: 'customers' },
  credit_notes: { singular: 'nota de crédito', party: 'Cliente', partyResource: 'customers' },
  debit_notes: { singular: 'nota de débito', party: 'Proveedor', partyResource: 'suppliers' },
  payments: { singular: 'pago', party: 'Proveedor', partyResource: 'suppliers' },
  receipts: { singular: 'recibo', party: 'Cliente', partyResource: 'customers' },
} as const
export const tradeResources = new Set<string>(Object.keys(config))
