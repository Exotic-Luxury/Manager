import type { components as Root } from './generated/get-default'
import type { components as Businesses } from './generated/get-businesses'
import type { components as Tabs } from './generated/get-tabs'
import type { components as CustomerApi } from './generated/get-customer'
import type { components as CustomerBatchApi } from './generated/get-customer-batch'
import type { components as SupplierApi } from './generated/get-supplier'
import type { components as InvoiceApi } from './generated/get-sales-invoice-view'
import type { components as CurrencyApi } from './generated/get-base-currency'

export type DefaultResource = Root['schemas']['DefaultResource']
export type BusinessesResource = Businesses['schemas']['BusinessesResource']
export type TabsResource = Tabs['schemas']['TabsResource']
export type Customer = CustomerApi['schemas']['Customer']
export type Supplier = SupplierApi['schemas']['Supplier']
export type InvoiceView = InvoiceApi['schemas']['TransactionView']
export type BaseCurrency = CurrencyApi['schemas']['BaseCurrency']

export interface Business {
  name: string
  tabsUrl: string
}

// API v2 table cells are calculated by Manager. Preserve decimal tokens as strings.
export interface Money {
  value: string
  currency: string | null
}

export interface CustomerRow {
  key: string
  code: string | null
  name: string | null
  emailAddress: string | null
  accountsReceivable: Money | null
  status: string | null
}

export interface SupplierRow {
  key: NonNullable<Supplier['key']>
  code: string | null
  name: string | null
  emailAddress: string | null
  accountsPayable: Money | null
  status: string | null
}

export type ManagerRecord = Record<string, unknown>

export interface ManagerActions {
  create?: { href: string }
  edit?: { href: string }
  delete?: { href: string }
}

export interface ManagerItem {
  key: string
  item: ManagerRecord
  _actions: ManagerActions
}

export interface ManagerBatch {
  items: ManagerItem[]
  _links?: Record<string, { href: string }>
  _actions: ManagerActions
  totalRecords: CustomerBatchApi['schemas']['BusinessObjectsResourceOfCustomer']['totalRecords']
}

export interface SalesInvoiceRow {
  key: string
  issueDate: string | null
  reference: string | null
  customer: string | null
  description: string | null
  invoiceAmount: Money | null
  balanceDue: Money | null
  status: string | null
}

export interface PageResult<T> {
  rows: T[]
  total: number
}
