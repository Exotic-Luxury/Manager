import { ChevronLeft, Magnifier } from '@gravity-ui/icons'
import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { api, businessApi, businessPath, formatDecimal, type Page } from '../shared/api'
import type { components } from '../shared/generated'
import { Empty, ErrorMessage, Loading, Pager } from '../shared/ui'
import { ManualValuation } from './manual-valuation'

type Schema = components['schemas']
const today = () => new Date().toLocaleDateString('sv-SE', { timeZone: 'America/Bogota' })
const amount = (value: string | null) => value === null ? '—' : formatDecimal(value)

export function InventoryValuation({ business, record, canEdit, canReadLedger }: { business: string; record?: string; canEdit: boolean; canReadLedger: boolean }) {
  if (record && record !== 'new') return <CostHistory business={business} item={record} canEdit={canEdit} canReadLedger={canReadLedger} />
  return <ValueList business={business} />
}

function ValueList({ business }: { business: string }) {
  const [day, setDay] = useState(today()), [term, setTerm] = useState(''), [filter, setFilter] = useState('')
  const [page, setPage] = useState(1)
  const query = useQuery({
    queryKey: ['business', business, 'inventory_items', 'valuation', day, filter, page],
    enabled: !!day,
    queryFn: () => api<Page<Schema['InventoryValuationOutput']>>(businessApi(business,
      'inventory_items/valuation/?' + new URLSearchParams({ as_of: day, page: String(page), ...(filter ? { item_code: filter } : {}) }))),
  })
  return <section className="panel">
    <div className="form-panel"><p className="muted">Consulta las existencias físicas, unidades propias y valor contable a una fecha. La valoración usa el método configurado. Las salidas FIFO consumen los lotes propios más antiguos; el costo medio de la tabla se presenta como referencia.</p></div>
    <form className="table-toolbar" onSubmit={event => { event.preventDefault(); setFilter(term); setPage(1) }}>
      <label className="field"><span>Valoración al</span><input type="date" value={day} required onChange={event => { setDay(event.target.value); setPage(1) }} /></label>
      <label className="field search-field"><span>Código de artículo exacto</span><div className="input-icon"><Magnifier /><input value={term} onChange={event => setTerm(event.target.value)} /></div></label>
      <button className="button secondary">Buscar</button>
      {filter && <button type="button" className="button plain" onClick={() => { setTerm(''); setFilter(''); setPage(1) }}>Limpiar</button>}
    </form>
    {!day ? <Empty>Selecciona una fecha de corte.</Empty> : query.isPending ? <Loading /> : query.isError ? <ErrorMessage error={query.error} /> : <>
      <div className="table-scroll" tabIndex={0} role="region" aria-label="Valoración del inventario"><table className="valuation-table"><thead><tr><th>Código de artículo</th><th>Producto</th><th>Método</th><th className="numeric">Cantidad física</th><th className="numeric">Cantidad propia</th><th className="numeric">Costo medio base</th><th className="numeric">Valor base</th><th>Estado</th></tr></thead>
        <tbody>{query.data.results.map(row => <tr key={row.id}>
          <td className="mono">{row.item_code}</td><td><Link className="record-link" to={businessPath(business, 'inventory_items/' + row.id) + '?tab=valuation'}>{row.name}</Link></td>
          <td>{({ weighted_average_cost: 'Promedio móvil', first_in_first_out: 'FIFO', manual: 'Manual' })[row.valuation_method]}</td><td className="numeric">{amount(row.physical_quantity)}</td><td className="numeric">{amount(row.owned_quantity)}</td>
          <td className="numeric">{amount(row.average_cost_base)}</td><td className="numeric">{amount(row.value_base)}{row.value_base !== null && ' ' + row.currency_code}</td>
          <td>{row.reconciliation_required ? <span className="status-tag partial">Requiere conciliación</span> : <span className="status-tag active">Conciliado</span>}</td>
        </tr>)}</tbody></table></div>
      {!query.data.results.length && <Empty>No se encontraron productos para esta consulta.</Empty>}
      <Pager data={query.data} page={page} setPage={setPage} />
    </>}
  </section>
}

const sourceLabels: Record<string, string> = {
  purchase_invoices: 'Factura de compra', sales_invoices: 'Factura de venta', inventory_write_offs: 'Baja de inventario', production_orders: 'Orden de producción', opening_balances: 'Saldo inicial', credit_notes: 'Devolución de venta', debit_notes: 'Devolución al proveedor',
}

function CostHistory({ business, item, canEdit, canReadLedger }: { business: string; item: string; canEdit: boolean; canReadLedger: boolean }) {
  const [page, setPage] = useState(1)
  const detail = useQuery({ queryKey: ['business', business, 'inventory_items', 'detail', item],
    queryFn: () => api<Schema['InventoryItem']>(businessApi(business, 'inventory_items/' + item + '/')) })
  const movements = useQuery({
    queryKey: ['business', business, 'inventory_items', item, 'cost_movements', page],
    queryFn: () => api<Page<Schema['StockCostLayerOutput']>>(businessApi(business, 'inventory_items/' + item + '/cost_movements/?page=' + page)),
  })
  return <><Link className="back-link" to={businessPath(business, 'inventory_items') + '?tab=valuation'}><ChevronLeft /> Volver a valoración</Link>
    <div className="page-heading"><div><h1>{detail.data?.name ?? 'Historial de valoración'}</h1>{detail.data && <p className="muted">{detail.data.item_code}</p>}</div></div>
    {detail.isError && <ErrorMessage error={detail.error} />}
    {detail.data?.valuation_method === 'manual' && <ManualValuation business={business} item={detail.data} canEdit={canEdit} canReadLedger={canReadLedger} />}
    <div className="panel">
      {movements.isPending ? <Loading /> : movements.isError ? <ErrorMessage error={movements.error} /> : <>
        <div className="table-scroll" tabIndex={0} role="region" aria-label="Movimientos de valoración"><table className="valuation-table"><thead><tr><th>Fecha</th><th>Documento de origen</th><th className="numeric">Cantidad</th><th className="numeric">Valor base</th><th className="numeric">Cantidad acumulada</th><th className="numeric">Valor acumulado</th><th>Asiento</th></tr></thead>
          <tbody>{movements.data.results.map(row => <tr key={row.id}><td>{row.effective_date}</td><td>
            {row.adjustment_id ? <span>{row.reference || 'Ajuste de valoración'}</span> : row.document_id ? <Link className="record-link" to={businessPath(business, row.resource + '/' + row.document_id)}>{row.reference || sourceLabels[row.resource]}</Link> : sourceLabels[row.resource] ?? row.resource}
            {row.manual_unit_cost_base != null && <div className="muted small">Costo unitario manual {amount(row.manual_unit_cost_base)}</div>}
            {row.is_reversal && <div className="muted small">Reversión</div>}
            {row.fifo_allocations.length>0&&<ul className="muted small mt-2" aria-label="Lotes consumidos FIFO">{row.fifo_allocations.map(lot=><li key={lot.lot_layer_id}>
              {lot.opening_document_id?<Link className="record-link" to={businessPath(business,'opening_balances/'+lot.opening_document_id)}>{lot.opening_reference||lot.effective_date}</Link>:lot.production_document_id?<Link className="record-link" to={businessPath(business,'production_orders/'+lot.production_document_id)}>{lot.production_reference||lot.effective_date}</Link>:lot.credit_note_document_id?<Link className="record-link" to={businessPath(business,'credit_notes/'+lot.credit_note_document_id)}>{lot.credit_note_reference||lot.effective_date}</Link>:lot.purchase_document_id?<Link className="record-link" to={businessPath(business,'purchase_invoices/'+lot.purchase_document_id)}>{lot.purchase_reference||lot.effective_date}</Link>:lot.effective_date} · {amount(lot.quantity)} u. · {amount(lot.value_base)} base
            </li>)}</ul>}
          </td><td className="numeric">{amount(row.quantity)}</td><td className="numeric">{amount(row.value_base)}</td>
          <td className="numeric">{amount(row.balance_quantity)}</td><td className="numeric">{amount(row.balance_value_base)}</td>
          <td>{row.posting_id ? <Link className="record-link" to={businessPath(business, 'ledger/' + row.posting_id) + '?tab=postings'}>Ver asiento</Link> : '—'}</td></tr>)}</tbody></table></div>
        {!movements.data.results.length && <Empty>Este producto todavía no tiene movimientos de valoración registrados.</Empty>}
        <Pager data={movements.data} page={page} setPage={setPage} />
      </>}
    </div>
  </>
}
