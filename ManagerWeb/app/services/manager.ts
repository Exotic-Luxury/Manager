import { parse, stringify } from 'lossless-json'
import type {
  BaseCurrency,
  Business,
  BusinessesResource,
  Customer,
  CustomerRow,
  DefaultResource,
  InvoiceView,
  ManagerBatch,
  ManagerItem,
  ManagerRecord,
  PageResult,
  SalesInvoiceRow,
  SupplierRow,
  TabsResource
} from '#shared/types/manager'

export class ManagerRequestError extends Error {
  constructor(
    public readonly status: number,
    message: string
  ) {
    super(message)
  }
}

export function managerErrorMessage(error: unknown): string {
  if (error && typeof error === 'object' && 'cause' in error && error.cause instanceof ManagerRequestError) {
    return managerErrorMessage(error.cause)
  }
  if (error instanceof ManagerRequestError) {
    if (error.status === 401)
      return 'La sesión no está disponible o tu usuario no tiene acceso a este recurso.'
    if (error.status === 403) return 'Tu usuario no tiene permiso para realizar esta operación.'
    if (error.status === 404) return 'El recurso solicitado ya no está disponible.'
    if (error.status === 400) return error.message || 'ManagerServer no pudo procesar la solicitud.'
    if (error.status === 502 || error.status === 503) return 'No se pudo conectar con ManagerServer.'
    return 'ManagerServer devolvió una respuesta inesperada.'
  }
  return 'No se pudo completar la consulta. Comprueba la conexión e inténtalo de nuevo.'
}

interface RequestOptions {
  signal?: AbortSignal
  headers?: Record<string, string>
  lossless?: boolean | 'preserve'
  method?: 'GET' | 'POST' | 'PUT' | 'DELETE'
  body?: unknown
  onResponse?: (response: Response) => void
}

async function read<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const url = new URL(path, window.location.origin)
  if (url.origin !== window.location.origin || !/^\/api[24](?:\/|$)/.test(url.pathname)) {
    throw new ManagerRequestError(400, 'Enlace de API no válido')
  }
  const response = await fetch(url, {
    method: options.method ?? 'GET',
    credentials: 'same-origin',
    cache: 'no-store',
    headers: {
      Accept: 'application/json',
      ...(options.body !== undefined ? { 'Content-Type': 'application/json' } : {}),
      ...options.headers
    },
    body: options.body === undefined ? undefined : stringify(options.body),
    signal: options.signal
      ? AbortSignal.any([options.signal, AbortSignal.timeout(15000)])
      : AbortSignal.timeout(15000)
  })
  if (!response.ok) {
    const problem = await response.json().catch(() => null)
    throw new ManagerRequestError(
      response.status,
      typeof problem?.message === 'string' ? problem.message : response.statusText
    )
  }
  const text = await response.text()
  if (!text && (response.status === 200 || response.status === 204)) return null as T
  if (!response.headers.get('content-type')?.includes('json')) {
    throw new ManagerRequestError(502, 'Respuesta distinta de JSON')
  }
  options.onResponse?.(response)
  // Keep the original decimal representation instead of converting it to a floating-point number.
  return (
    options.lossless === 'preserve'
      ? parse(text)
      : options.lossless
        ? parse(text, null, { parseNumber: (value) => value })
        : JSON.parse(text)
  ) as T
}

function query(path: string, values: Record<string, string | number>): string {
  return `${path}?${new URLSearchParams(Object.entries(values).map(([key, value]) => [key, String(value)]))}`
}

export async function listBusinesses(signal?: AbortSignal): Promise<Business[]> {
  const root = await read<DefaultResource>('/api4', { signal })
  const href = root._links?.businesses?.href
  if (!href) throw new ManagerRequestError(502, 'No se encontró el recurso de empresas')
  const result = await read<BusinessesResource>(href, { signal })
  return (result.businesses ?? []).flatMap((business) => {
    const tabsUrl = business._links?.tabs?.href
    return business.name && tabsUrl ? [{ name: business.name, tabsUrl }] : []
  })
}

export function listTabs(business: Business, signal?: AbortSignal) {
  return read<TabsResource>(business.tabsUrl, { signal })
}

interface TableQuery {
  page: number
  pageSize: number
  term?: string
  signal?: AbortSignal
}

interface LegacyTable<T> {
  customers?: T[]
  suppliers?: T[]
  salesInvoices?: T[]
  totalRecords: string
}

async function listTable<T>(
  table: 'customers' | 'suppliers' | 'sales-invoices',
  business: string,
  options: TableQuery
): Promise<PageResult<T>> {
  const isInvoice = table === 'sales-invoices'
  const path = query(`/api2/${table}`, {
    skip: (options.page - 1) * options.pageSize,
    pageSize: options.pageSize,
    term: options.term ?? '',
    fields: isInvoice
      ? 'IssueDate,Reference,Customer,Description,InvoiceAmount,BalanceDue,Status'
      : `Code,Name,EmailAddress,${table === 'customers' ? 'AccountsReceivable' : 'AccountsPayable'},Status`,
    sortBy: isInvoice ? 'IssueDate' : 'Name',
    sortByDesc: isInvoice ? 'true' : 'false'
  })
  const result = await read<LegacyTable<T>>(path, {
    headers: { 'Manager-Business': encodeURIComponent(business) },
    signal: options.signal,
    lossless: true
  })
  const rows = isInvoice ? result.salesInvoices : result[table]
  const total = Number(result.totalRecords)
  if (!Array.isArray(rows) || !Number.isSafeInteger(total) || total < 0) {
    throw new ManagerRequestError(502, 'Respuesta de listado no válida')
  }
  return { rows, total }
}

export function listCustomers(business: string, options: TableQuery) {
  return listTable<CustomerRow>('customers', business, options)
}

export function listSuppliers(business: string, options: TableQuery) {
  return listTable<SupplierRow>('suppliers', business, options)
}

export function listSalesInvoices(business: string, options: TableQuery) {
  return listTable<SalesInvoiceRow>('sales-invoices', business, options)
}

export function getCustomer(business: string, key: string, signal?: AbortSignal) {
  return read<Customer | null>(query('/api4/customer', { business, key }), { signal, lossless: true })
}

export function getInvoice(business: string, key: string, signal?: AbortSignal) {
  return read<InvoiceView | null>(query('/api4/sales-invoice-view', { business, key, language: 'es' }), {
    signal,
    lossless: true
  })
}

export function getBaseCurrency(business: string, signal?: AbortSignal) {
  return read<BaseCurrency>(query('/api4/base-currency', { business }), { signal })
}

export function getCollection(
  business: string,
  resource: string,
  options: { skip?: number; pageSize?: number; key?: string; signal?: AbortSignal; preserve?: boolean } = {}
) {
  return read<ManagerBatch>(
    query(`/api4/${resource}-batch`, {
      business,
      skip: options.skip ?? 0,
      pageSize: options.pageSize ?? 200,
      ...(options.key ? { keys: options.key } : {})
    }),
    { signal: options.signal, lossless: options.preserve ? 'preserve' : true }
  )
}

export async function listCatalog(business: string, resource: string, signal?: AbortSignal) {
  const records = new Map<string, ManagerItem>()
  let skip = 0
  let actions: ManagerBatch['_actions'] = {}
  for (;;) {
    const result = await getCollection(business, resource, { skip, signal })
    actions = result._actions
    for (const entry of result.items) records.set(entry.key, entry)
    skip += result.items.length
    if (!result.items.length || skip >= Number(result.totalRecords)) break
  }
  return { records: [...records.values()], actions }
}

export async function getRecordForm(
  business: string,
  resource: string,
  key?: string,
  singleton = false,
  signal?: AbortSignal
) {
  if (singleton) {
    let canEdit = false
    const record = await read<ManagerRecord>(query(`/api4/${resource}`, { business }), {
      signal,
      lossless: 'preserve',
      onResponse: (response) => {
        canEdit = response.headers.get('Manager-Can-Update') === 'true'
      }
    })
    return { record, canEdit, canDelete: false }
  }
  const result = await getCollection(business, resource, {
    key,
    pageSize: key ? 1 : 0,
    preserve: true,
    signal
  })
  if (!key) {
    const href = result._links?.defaults?.href
    const record =
      result._actions.create && href ? await read<ManagerRecord>(href, { signal, lossless: 'preserve' }) : {}
    return { record, canEdit: Boolean(result._actions.create), canDelete: false }
  }
  const entry = result.items.find((item) => item.key.toLowerCase() === key.toLowerCase())
  if (!entry) throw new ManagerRequestError(404, 'Registro no encontrado')
  return {
    record: entry.item,
    canEdit: Boolean(entry._actions.edit),
    canDelete: Boolean(entry._actions.delete)
  }
}

export function saveRecord(
  business: string,
  resource: string,
  value: ManagerRecord,
  options: { key?: string; singleton?: boolean; expectedTimestamp?: unknown } = {}
) {
  const method = options.key || options.singleton ? 'PUT' : 'POST'
  return read<string | boolean>(`/api4/${resource}`, {
    method,
    body: {
      business,
      value,
      ...(options.key ? { key: options.key } : {}),
      ...(options.expectedTimestamp != null ? { expectedTimestamp: options.expectedTimestamp } : {})
    }
  })
}

export function deleteRecord(business: string, resource: string, key: string) {
  return read<boolean>(query(`/api4/${resource}`, { business, key }), { method: 'DELETE' })
}
