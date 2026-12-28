export const settings = {
  goods_receipts: { singular: 'recepción', party: 'Proveedor', partyResource: 'suppliers', orderResource: 'purchase_orders', action: 'Recibir mercancía' },
  delivery_notes: { singular: 'entrega', party: 'Cliente', partyResource: 'customers', orderResource: 'sales_orders', action: 'Entregar mercancía' },
  inventory_write_offs: { singular: 'baja', party: '', partyResource: '', orderResource: '', action: 'Confirmar baja' },
  inventory_transfers: { singular: 'traslado', party: '', partyResource: '', orderResource: '', action: 'Trasladar mercancía' },
} as const
export type Resource = keyof typeof settings
export const stockResources = new Set<string>(['inventory_locations', ...Object.keys(settings)])
