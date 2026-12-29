import type { components } from './generated'

export type Business = components['schemas']['Business']
export type Session = components['schemas']['Session']
export type Module = components['schemas']['Module']
export type Customer = components['schemas']['Customer']
export type SearchResult = components['schemas']['SearchResult']
export type Metric = components['schemas']['Metric']
export type Page<T> = { count: number; next?: string | null; previous?: string | null; results: T[] }
export type ReferenceRow = { id: string; name?: string; description?: string; code?: string;
  item_code?: string; reference?: string }
export type CustomerInput = Pick<Customer, 'name' | 'code' | 'email' | 'phone' | 'billing_address' | 'is_active' | 'currency_id' | 'control_account_id' | 'division_id' | 'tax_identifier' | 'payment_terms_days'>

export class ApiError extends Error {
  constructor(message: string, readonly status: number) { super(message) }
}

function csrf(): string {
  const token = document.cookie.split('; ').find(cookie => cookie.startsWith('csrftoken='))
  return token ? decodeURIComponent(token.slice('csrftoken='.length)) : ''
}

export async function api<T>(path: string, options: RequestInit = {}): Promise<T> {
  const headers = new Headers(options.headers)
  if (options.body && !(options.body instanceof FormData)) headers.set('Content-Type', 'application/json')
  if (options.method && !['GET', 'HEAD'].includes(options.method)) headers.set('X-CSRFToken', csrf())
  const response = await fetch('/api/v1/' + path, { ...options, headers, credentials: 'same-origin' })
  if (response.status === 204) return undefined as T
  const content = await response.json().catch(() => null)
  if (!response.ok) throw new ApiError(content?.message ?? 'No se pudo completar la solicitud.', response.status)
  return content as T
}

export const businessApi = (business: string, path: string) => `businesses/${business}/${path}`
export const businessPath = (business: string, resource = '') => `/businesses/${business}/${resource}`.replace(/\/$/, '')
export const identifiers: Record<string, string> = {
  bank_and_cash_accounts: 'code', inter_account_transfers: 'reference', bank_reconciliations: 'reference',
  inventory_locations: 'code', goods_receipts: 'reference', delivery_notes: 'reference', inventory_transfers: 'reference', inventory_write_offs: 'reference',
  customers: 'code', suppliers: 'code', projects: 'code', non_inventory_items: 'code', inventory_items: 'item_code', inventory_kits: 'item_code', production_orders: 'reference',
  sales_quotes: 'reference', purchase_quotes: 'reference', purchase_orders: 'reference', sales_orders: 'reference', purchase_invoices: 'reference', sales_invoices: 'reference', credit_notes: 'reference', debit_notes: 'reference',
}
export const fieldLabels: Record<string, string> = { code: 'Código', item_code: 'Código de artículo', reference: 'Referencia' }

export function formatDecimal(value: string): string {
  const exponential = /^([+-]?)(\d+)(?:\.(\d+))?[eE]([+-]?\d+)$/.exec(value)
  if (exponential) {
    const [, sign, whole, fraction = '', exponent] = exponential
    const digits = whole + fraction
    const point = whole.length + Number(exponent)
    value = sign + (point <= 0 ? '0.' + '0'.repeat(-point) + digits
      : point >= digits.length ? digits + '0'.repeat(point - digits.length)
      : digits.slice(0, point) + '.' + digits.slice(point))
  }
  const [whole, fraction] = value.split('.')
  const significant = fraction?.replace(/0+$/, '')
  const integer = whole.replace(/^(-?)0+(?=\d)/, '$1')
  if (!significant && (integer === '-0' || integer === '+0')) return '0'
  return significant ? integer + '.' + significant : integer
}

// Solo para lectura. Los campos editables y los datos enviados conservan la precisión original.
export function formatAmount(value: string): string {
  const [integer, fraction] = formatDecimal(value).split('.')
  const grouped = integer.replace(/\B(?=(\d{3})+(?!\d))/g, '.')
  return fraction ? grouped + ',' + fraction : grouped
}

export function formatDate(value: string): string {
  return value.replace(/^(\d{4})-(\d{2})-(\d{2})$/, '$3/$2/$1')
}
