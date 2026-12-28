import { ChevronLeft, Magnifier, Plus, TrashBin } from '@gravity-ui/icons'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { api, businessApi, businessPath, formatDecimal, type Module, type Page } from '../shared/api'
import type { components } from '../shared/generated'
import { DetailDialog, Empty, ErrorMessage, Loading, Pager } from '../shared/ui'
import { CatalogPanel, catalogSpecs, RelationControl } from './catalogs'
import { DocumentCustomFields, DocumentFieldDisplay, LineFieldDisplay, useCustomDocumentValues } from './custom-fields'
import { DocumentHeader, DocumentFooter, DocumentPDFLink, DocumentEmailPanel, PresentationEditor, usePresentation } from './document-preferences'
import { settings, type Resource } from './stock-config'
import { StockInvoiceLinks } from './stock-invoice-links'

type Schema = components['schemas']
type StockDoc = Schema['GoodsReceiptOutput'] | Schema['DeliveryNoteOutput'] | Schema['InventoryTransferOutput'] | Schema['WriteOffOutput']
type Order = Schema['PurchaseOrder'] | Schema['SalesOrder']
type Line = { key: string; line_id?: string; inventory_item_id: string; order_line_id: string; quantity: string; description: string }
type Context = { business: string; module: Module; modules: Module[] }

const today = () => new Date().toLocaleDateString('sv-SE', { timeZone: 'America/Bogota' })
const statusLabel = (status: string) => ({ draft: 'Borrador', posted: 'Confirmado', reversed: 'Revertido' }[status] ?? status)
const emptyLine = (): Line => ({ key: crypto.randomUUID(), inventory_item_id: '', order_line_id: '', quantity: '1', description: '' })
const quantity = (value: string) => formatDecimal(value)

function Status({ value }: { value: string }) {
  return <span className={'status-tag ' + (value === 'posted' ? 'active' : '')}>{statusLabel(value)}</span>
}

function StockBalances({ business, record, history = false }: { business: string; record?: string; history?: boolean }) {
  const [location, setLocation] = useState(record ?? '')
  const navigate = useNavigate()
  const [date, setDate] = useState(today()), [term, setTerm] = useState('')
  const [filter, setFilter] = useState(''), [page, setPage] = useState(1)
  const inventory = useQuery({
    queryKey: ['business', business, 'inventory_locations', location, history ? 'movements' : 'stock', date, filter, page],
    enabled: !!location && !!date,
    queryFn: () => api<Page<Schema['StockBalance'] | Schema['StockMovement']>>(businessApi(business, 'inventory_locations/' + location + (history ? '/movements/?' : '/stock/?') +
      new URLSearchParams({ as_of: date, page: String(page), ...(filter ? { item_code: filter } : {}) }))),
  })
  return <section className="panel">
    <div className="form-panel"><p className="muted">{history ? 'Consulta las entradas, salidas y reversos registrados en el almacén.' : 'Consulta las cantidades físicas por almacén y fecha. El valor contable y las cantidades propias se consultan en Valoración de productos.'}</p>
      <div className="form-grid mt-4">
        <RelationControl business={business} endpoint="inventory_locations" label="Almacén" value={location}
          onChange={value => { setLocation(value); setPage(1); navigate(businessPath(business, 'inventory_locations' + (value ? '/' + value : '')) + '?tab=' + (history ? 'movements' : 'stock')) }} required />
        <label className="field"><span>{history ? 'Movimientos hasta' : 'Existencias al'}</span><input type="date" max={today()} value={date} onChange={e => { setDate(e.target.value); setPage(1) }} /></label>
      </div>
      <form className="table-toolbar" onSubmit={e => { e.preventDefault(); setFilter(term); setPage(1) }}>
        <label className="field search-field"><span>Código de artículo exacto</span><div className="input-icon"><Magnifier /><input value={term} onChange={e => setTerm(e.target.value)} /></div></label>
        <button className="button secondary">Buscar</button>
        {filter && <button type="button" className="button plain" onClick={() => { setTerm(''); setFilter(''); setPage(1) }}>Limpiar</button>}
      </form>
    </div>
    {!location || !date ? <Empty>Selecciona un almacén y la fecha para consultar existencias.</Empty> : inventory.isPending ? <Loading /> : inventory.isError ? <ErrorMessage error={inventory.error} /> : <>
      {history ? <div className="table-scroll" tabIndex={0} role="region" aria-label="Historial de existencias"><table><thead><tr><th>Fecha</th><th>Producto</th><th>Documento</th><th className="numeric">Cantidad</th></tr></thead>
        <tbody>{inventory.data.results.map(row => 'effective_date' in row && <tr key={row.id}><td>{row.effective_date}</td><td>{row.item_name}<div className="muted text-xs">{row.item_code}</div></td>
          <td>{row.document_id ? <Link className="record-link" to={businessPath(business, row.resource + '/' + row.document_id)}>{row.reference}</Link> : settings[row.resource as Resource]?.singular??(row.resource==='credit_notes'?'Devolución de venta':row.resource==='debit_notes'?'Devolución al proveedor':row.resource)}{row.is_reversal && <div className="muted text-xs">Reversión</div>}</td>
          <td className="numeric">{quantity(row.quantity)}</td></tr>)}</tbody></table></div> :
        <div className="table-scroll" tabIndex={0} role="region" aria-label="Existencias del almacén"><table><thead><tr><th>Código de artículo</th><th>Producto</th><th>Unidad</th><th className="numeric">Existencia física</th></tr></thead>
          <tbody>{inventory.data.results.map(row => 'inventory_item_id' in row && <tr key={row.inventory_item_id}><td className="mono">{row.item_code}</td><td>{row.item_name}</td><td>{row.unit_name || '—'}</td><td className="numeric">{quantity(row.quantity)}</td></tr>)}</tbody></table></div>}
      {!inventory.data.results.length && <Empty>{history ? 'Sin movimientos para esta consulta.' : 'Sin existencias para esta consulta.'}</Empty>}
      <Pager data={inventory.data} page={page} setPage={setPage} />
    </>}
  </section>
}

function StockList({ business, module }: Context) {
  const resource = module.code as Resource, config = settings[resource]
  const path = businessPath(business, resource)
  const [params, setParams] = useSearchParams()
  const reference = params.get('reference') ?? '', orderId = params.get('order_id') ?? '', status = params.get('status') ?? ''
  const page = Number(params.get('page') ?? 1)
  const [term, setTerm] = useState(reference)
  const list = useQuery({
    queryKey: ['business', business, resource, reference, status, orderId, page],
    queryFn: () => api<Page<StockDoc>>(businessApi(business, resource + '/?' + new URLSearchParams({
      page: String(page), ...(reference ? { reference } : {}), ...(status ? { status } : {}), ...(orderId ? { order_id: orderId } : {}),
    }))),
  })
  const update = (changes: Record<string, string>) => setParams(Object.fromEntries(
    Object.entries({ reference, status, order_id: orderId, ...changes }).filter(([, value]) => value)))
  return <><div className="page-heading"><div><h1>{module.label}</h1><p className="muted">Movimientos físicos por almacén.</p></div>
    {module.can_edit && <Link className="button primary" to={path + '/new' + (orderId ? '?order=' + orderId : '')}><Plus /> Crear {config.singular}</Link>}</div>
    <div className="panel"><form className="table-toolbar" onSubmit={e => { e.preventDefault(); update({ reference: term, page: '' }) }}>
      <label className="field search-field"><span>Referencia exacta</span><div className="input-icon"><Magnifier /><input value={term} onChange={e => setTerm(e.target.value)} /></div></label>
      <label className="field"><span>Estado</span><select value={status} onChange={e => update({ status: e.target.value, page: '' })}>
        <option value="">Todos</option>{['draft', 'posted', 'reversed'].map(value => <option key={value} value={value}>{statusLabel(value)}</option>)}</select></label>
      <button className="button secondary">Buscar</button>
      {(reference || status || orderId) && <button type="button" className="button plain" onClick={() => { setTerm(''); setParams({}) }}>Limpiar filtros</button>}
    </form>
      {list.isPending ? <Loading /> : list.isError ? <ErrorMessage error={list.error} /> : <>
        <div className="table-scroll" tabIndex={0} role="region" aria-label={module.label}><table><thead><tr><th>Referencia</th><th>Fecha</th><th>Almacén{resource === 'inventory_transfers' ? ' de origen' : ''}</th><th>{resource === 'inventory_write_offs' ? 'Costo base' : config.party || 'Destino'}</th><th>Estado</th></tr></thead>
          <tbody>{list.data.results.map(doc => <tr key={doc.id}><td><Link className="record-link" to={path + '/' + doc.id}>{doc.reference}</Link></td><td>{doc.document_date}</td><td>{doc.location_name}</td><td>{'expense_account_id' in doc ? quantity(doc.total_base) : 'party_name' in doc ? doc.party_name : doc.destination_name}</td><td><Status value={doc.status} /></td></tr>)}</tbody></table></div>
        {!list.data.results.length && <Empty>{reference ? 'No se encontraron coincidencias exactas.' : 'Todavía no hay movimientos.'}</Empty>}
        <Pager data={list.data} page={page} setPage={next => update({ page: String(next) })} />
      </>}
    </div></>
}

function orderLines(order: Order): Line[] {
  return order.lines.filter(line => line.inventory_item_id && line.pending_fulfillment_quantity && quantity(line.pending_fulfillment_quantity) !== '0')
    .map(line => ({ key: crypto.randomUUID(), inventory_item_id: line.inventory_item_id!, order_line_id: line.id,
      quantity: quantity(line.pending_fulfillment_quantity!), description: line.description }))
}

function StockForm({ business, module, modules, doc, source }: Context & { doc?: StockDoc; source?: Order }) {
  const resource = module.code as Resource, config = settings[resource], path = businessPath(business, resource)
  const transfer = resource === 'inventory_transfers'
  const writeOff = resource === 'inventory_write_offs'
  const [reference, setReference] = useState(doc?.reference ?? ''), [description, setDescription] = useState(doc?.description ?? '')
  const [date, setDate] = useState(doc?.document_date ?? today()), [location, setLocation] = useState(doc?.location_id ?? '')
  const [expense, setExpense] = useState(doc && 'expense_account_id' in doc ? doc.expense_account_id : '')
  const [project,setProject]=useState(doc&&'project_id' in doc?doc.project_id??'':'')
  const [destination, setDestination] = useState(doc && 'destination_id' in doc ? doc.destination_id : '')
  const [party, setParty] = useState(doc && 'party_id' in doc ? doc.party_id : source?.party_id ?? '')
  const [orderId, setOrderId] = useState(doc && 'order_id' in doc ? doc.order_id ?? '' : source?.id ?? '')
  const [lines, setLines] = useState<Line[]>(doc ? doc.lines.map(line => ({ key: line.id, line_id:line.id, inventory_item_id: line.inventory_item_id,
    order_line_id: 'order_line_id' in line ? line.order_line_id ?? '' : '', quantity: quantity(line.quantity), description: line.description })) :
    source ? orderLines(source) : [emptyLine()])
  const [error, setError] = useState<unknown>(), [busy, setBusy] = useState(false)
  const navigate = useNavigate(), qc = useQueryClient()
  const order = useQuery({
    queryKey: ['business', business, config.orderResource, 'detail', orderId], enabled: !!orderId,
    queryFn: () => api<Order>(businessApi(business, config.orderResource + '/' + orderId + '/')),
  })
  const updateLine = (key: string, changes: Partial<Line>) => setLines(previous => previous.map(line => line.key === key ? { ...line, ...changes } : line))
  async function submit(event: FormEvent) {
    event.preventDefault(); setBusy(true); setError(undefined)
    try {
      const result = await api<StockDoc>(businessApi(business, resource + '/' + (doc ? doc.id + '/' : '')), {
        method: doc ? 'PUT' : 'POST', headers: doc ? { 'If-Match': '"' + doc.version + '"' } : {},
        body: JSON.stringify({ reference, description, document_date: date, location_id: location,
          ...(transfer ? { destination_id: destination } : writeOff ? { expense_account_id: expense,project_id:project||null } : { party_id: party, order_id: orderId || null }),
          lines: lines.map(line => ({ line_id:line.line_id??null,inventory_item_id: line.inventory_item_id, quantity: line.quantity, description: line.description,
            ...(config.orderResource ? { order_line_id: line.order_line_id || null } : {}) })) }),
      })
      await qc.invalidateQueries({ queryKey: ['business', business] })
      navigate(path + '/' + result.id)
    } catch (err) { setError(err) } finally { setBusy(false) }
  }
  return <><Link className="back-link" to={doc ? path + '/' + doc.id : path}><ChevronLeft /> Volver</Link>
    <div className="page-heading"><div><h1>{doc ? 'Editar ' : 'Crear '}{config.singular}</h1><p className="muted">{writeOff ? 'Confirma la cantidad a retirar. La baja registra el costo promedio de las unidades propias en la cuenta de gasto seleccionada.' : 'Guarda el borrador y confirma cuando la mercancía se haya movido.'}</p></div></div>
    <form className="panel form-panel" onSubmit={submit}>
      {error !== undefined && <ErrorMessage error={error} />}
      <fieldset disabled={busy}><div className="form-grid">
        <label className="field"><span>Referencia</span><input maxLength={255} required value={reference} onChange={e => setReference(e.target.value)} /></label>
        <label className="field"><span>Fecha</span><input type="date" required value={date} onChange={e => setDate(e.target.value)} /></label>
        <RelationControl business={business} endpoint="inventory_locations" label={transfer ? 'Almacén de origen' : 'Almacén'} value={location} required onChange={setLocation} filter={row => !!row.is_active} />
        {transfer ? <RelationControl business={business} endpoint="inventory_locations" label="Almacén de destino" value={destination} required
          onChange={setDestination} filter={row => !!row.is_active && row.id !== location} /> : writeOff ?
          <RelationControl business={business} endpoint="ledger/accounts" label="Cuenta de gasto" value={expense} required
            onChange={setExpense} filter={row => !!row.is_active && row.group_kind === 'expense' && row.role === 'general'} /> : <>
          <RelationControl business={business} endpoint={config.partyResource} label={config.party} value={party} required
            onChange={value => { setParty(value); setOrderId(''); setLines([emptyLine()]) }} filter={row => !!row.is_active} />
          {modules.some(item => item.code === config.orderResource) && <RelationControl business={business} endpoint={config.orderResource}
            label="Orden vinculada" value={orderId} disabled={!party} onChange={value => { setOrderId(value); setLines([emptyLine()]) }}
            filter={row => row.status === 'issued' && row.party_id === party} />}
        </>}
        {writeOff&&modules.some(item=>item.code==='projects')&&<RelationControl business={business} endpoint="projects" label="Proyecto" value={project} onChange={setProject} filter={row=>row.is_active!==false}/>}
        <label className="field"><span>Descripción</span><input maxLength={255} value={description} onChange={e => setDescription(e.target.value)} /></label>
      </div>
      {orderId && <div className="mt-4">{order.isError ? <ErrorMessage error={order.error} /> : order.isPending ? <Loading /> :
        <button type="button" className="button secondary" onClick={() => setLines(orderLines(order.data))}>Cargar cantidades pendientes de la orden</button>}</div>}
      <div className="page-heading mt-5"><h2>Productos</h2><button type="button" className="button secondary" disabled={lines.length >= 250} onClick={() => setLines(previous => [...previous, emptyLine()])}><Plus /> Añadir producto</button></div>
      {lines.map((line, index) => <div className="panel form-panel mb-3" key={line.key}>
        <div className="form-grid">
          {orderId ? <label className="field"><span>Producto de la orden {index + 1}</span><select required value={line.order_line_id}
            onChange={e => { const row = order.data?.lines.find(item => item.id === e.target.value)
              updateLine(line.key, { order_line_id: e.target.value, inventory_item_id: row?.inventory_item_id ?? '',
                quantity: row?.pending_fulfillment_quantity ? quantity(row.pending_fulfillment_quantity) : '1', description: row?.description ?? '' }) }}>
            <option value="">Seleccionar</option>{order.data?.lines.filter(row => row.inventory_item_id).map(row => <option key={row.id} value={row.id}>{row.item_code || row.description} · {quantity(row.pending_fulfillment_quantity ?? '0')} pendiente</option>)}
          </select></label> : <RelationControl business={business} endpoint="inventory_items" label={'Producto ' + (index + 1)} required
            value={line.inventory_item_id} onChange={value => updateLine(line.key, { inventory_item_id: value })} filter={row => !!row.is_active} />}
          <label className="field"><span>Cantidad {index + 1}</span><input required inputMode="decimal" pattern="[0-9]+(\.[0-9]+)?" value={line.quantity} onChange={e => updateLine(line.key, { quantity: e.target.value })} /></label>
          <label className="field"><span>Detalle {index + 1}</span><input maxLength={255} value={line.description} onChange={e => updateLine(line.key, { description: e.target.value })} /></label>
          <div className="flex items-end"><button type="button" className="button plain" aria-label={'Quitar producto ' + (index + 1)} onClick={() => setLines(previous => previous.filter(row => row.key !== line.key))}><TrashBin /> Quitar</button></div>
        </div>
      </div>)}
      {!lines.length && <Empty>Agrega un producto para continuar.</Empty>}
      </fieldset>
      <div className="form-actions"><Link className="button secondary" to={doc ? path + '/' + doc.id : path}>Cancelar</Link><button className="button primary ml-auto" disabled={busy || !lines.length}>{busy ? 'Guardando…' : 'Guardar borrador'}</button></div>
    </form></>
}

function StockDetail({ business, module, modules, doc }: Context & { doc: StockDoc }) {
  const resource = module.code as Resource, config = settings[resource], path = businessPath(business, resource)
  const [error, setError] = useState<unknown>(), [busy, setBusy] = useState(false)
  const [reversing, setReversing] = useState(false), [date, setDate] = useState(today())
  const qc = useQueryClient(), navigate = useNavigate()
  const presentation=usePresentation(business,resource,doc.id)
  const custom=useCustomDocumentValues(business,resource,doc.id)
  const canReadEmail=modules.some(item=>item.code==='emails')
  async function mutate(action: 'confirm' | 'reverse' | 'delete') {
    if (!window.confirm(action === 'confirm' ? (resource === 'inventory_write_offs' ? '¿Confirmar la baja y contabilizar su costo?' : '¿Confirmar este movimiento físico?') : action === 'reverse' ? (resource === 'inventory_write_offs' ? '¿Revertir la baja física y su valor contable?' : '¿Revertir este movimiento físico?') : '¿Eliminar borrador?')) return
    setBusy(true); setError(undefined)
    try {
      await api(businessApi(business, resource + '/' + doc.id + '/' + (action === 'delete' ? '' : action + '/')), {
        method: action === 'delete' ? 'DELETE' : 'POST', headers: { 'If-Match': '"' + doc.version + '"' },
        ...(action === 'delete' ? {} : { body: JSON.stringify(action === 'reverse' ? { effective_date: date } : {}) }),
      })
      await qc.invalidateQueries({ queryKey: ['business', business] }); setReversing(false)
      if (action === 'delete') navigate(path)
    } catch (err) { setError(err) } finally { setBusy(false) }
  }
  return <><Link className="back-link" to={path}><ChevronLeft /> {module.label}</Link>
    <div className="page-heading"><div><h1>{doc.reference}</h1><p className="muted">{config.singular}{doc.description ? ' · ' + doc.description : ''}</p></div>
      <div className="document-actions"><DocumentPDFLink business={business} resource={resource} id={doc.id}/>{module.can_edit && doc.status === 'draft' && <>
        <Link className="button secondary" to={path + '/' + doc.id + '?edit=1'}>Editar</Link><button className="button primary" disabled={busy} onClick={() => void mutate('confirm')}>{config.action}</button></>}
        {module.can_edit && doc.status === 'posted' && !('invoice_id' in doc&&doc.invoice_id) && <button className="button secondary" disabled={busy} aria-haspopup="dialog" onClick={() => {setError(undefined);setReversing(true)}}>Revertir movimiento</button>}</div>
    </div>
    {!reversing && error !== undefined && <ErrorMessage error={error} />}
    <article className="panel printable-document" style={{borderTopColor:presentation.data?.accent_color,borderTopWidth:3}}><div className="document-paper-head"><div><p className="section-label">{presentation.data?.title??module.label}</p><p className="document-number">{doc.reference}</p></div><Status value={doc.status} /></div><DocumentHeader presentation={presentation.data}/><DocumentFieldDisplay data={custom.data?.header} top/>
      <dl className="document-meta"><div><dt>Fecha</dt><dd>{doc.document_date}</dd></div><div><dt>Almacén</dt><dd>{doc.location_name}</dd></div>
        {'destination_name' in doc ? <div><dt>Destino</dt><dd>{doc.destination_name}</dd></div> : 'expense_account_name' in doc ? <div><dt>Cuenta de gasto</dt><dd>{doc.expense_account_name}</dd></div> : <div><dt>{config.party}</dt><dd>{doc.party_name}</dd></div>}
        {'project_id' in doc&&doc.project_id&&modules.some(item=>item.code==='projects')&&<div><dt>Proyecto</dt><dd><Link className="record-link" to={businessPath(business,'projects/'+doc.project_id)}>Ver proyecto</Link></dd></div>}
        {'invoice_id' in doc&&doc.invoice_id&&<div><dt>Factura de origen</dt><dd>{modules.some(item=>item.code===(resource==='goods_receipts'?'purchase_invoices':'sales_invoices'))?<Link className="record-link" to={businessPath(business,(resource==='goods_receipts'?'purchase_invoices':'sales_invoices')+'/'+doc.invoice_id)}>Ver factura</Link>:'Movimiento automático'}</dd></div>}
        {'order_id' in doc && doc.order_id && modules.some(item => item.code === config.orderResource) && <div><dt>Orden de origen</dt><dd><Link className="record-link" to={businessPath(business, config.orderResource + '/' + doc.order_id)}>Abrir orden</Link></dd></div>}
      </dl><div className="table-scroll" tabIndex={0} role="region" aria-label="Líneas del movimiento"><table><thead><tr><th>Producto</th><th>Detalle</th><th className="numeric">Cantidad</th>{'expense_account_id' in doc && <th className="numeric">Costo base</th>}</tr></thead>
        <tbody>{doc.lines.map(line => <tr key={line.id}><td>{line.item_name}<div className="muted text-xs">{line.item_code}</div></td><td>{line.description || '—'}<LineFieldDisplay data={custom.data} record={line.id}/></td><td className="numeric">{quantity(line.quantity)}</td>{'cost_base' in line && <td className="numeric">{line.cost_base === null ? '—' : quantity(line.cost_base)}</td>}</tr>)}</tbody></table></div>
      {'expense_account_id' in doc && doc.status !== 'draft' && <div className="document-totals"><div className="document-grand"><span>Costo total base</span><strong>{quantity(doc.total_base)}</strong></div></div>}
      <DocumentFieldDisplay data={custom.data?.header}/><DocumentFooter presentation={presentation.data}/>
    </article>
    <DocumentCustomFields business={business} resource={resource} record={doc.id} writable={module.can_edit} data={custom.data}/>
    {presentation.data&&module.can_edit&&modules.some(item=>item.code==='document_templates'&&item.can_edit)&&<PresentationEditor business={business} resource={resource} id={doc.id} presentation={presentation.data}/>}
    {(resource==='goods_receipts'||resource==='delivery_notes')&&'invoice_id' in doc&&!doc.invoice_id&&doc.status!=='draft'&&modules.some(item=>item.code===(resource==='goods_receipts'?'purchase_invoices':'sales_invoices'))&&<StockInvoiceLinks business={business} resource={resource} document={doc} canEdit={module.can_edit}/>}
    {canReadEmail&&<DocumentEmailPanel business={business} resource={resource} id={doc.id} canSend={doc.status==='posted'&&module.can_edit&&modules.some(item=>item.code==='emails'&&item.can_edit)}/>}
    <div className="document-actions mt-5">
      {'posting_id' in doc && doc.posting_id && modules.some(item => item.code === 'ledger') && <Link className="button secondary" to={businessPath(business, 'ledger/' + doc.posting_id) + '?tab=postings'}>Ver asiento de baja</Link>}
      {modules.some(item => item.code === 'inventory_locations') && <Link className="button secondary" to={businessPath(business, 'inventory_locations/' + doc.location_id) + '?tab=stock'}>Consultar existencias del almacén</Link>}
      {module.can_edit && doc.status === 'draft' && <button className="button danger" disabled={busy} onClick={() => void mutate('delete')}>Eliminar borrador</button>}
    </div>
    {reversing && <DetailDialog title="Revertir movimiento" subtitle={doc.reference} onClose={() => {setError(undefined);setReversing(false)}}><form onSubmit={e => { e.preventDefault(); void mutate('reverse') }}>{error !== undefined && <ErrorMessage error={error} />}
      <p className="muted">{'expense_account_id' in doc ? 'Se registrará una cantidad y un costo compensatorios en la fecha indicada.' : 'Se registrará una cantidad compensatoria en la fecha indicada.'}</p><label className="field mt-4"><span>Fecha de reversión</span><input type="date" value={date} required min={doc.document_date} max={today()} onChange={e => setDate(e.target.value)} /></label>
      <div className="form-actions"><button type="button" className="button secondary" onClick={() => {setError(undefined);setReversing(false)}}>Cancelar</button><button className="button primary" disabled={busy}>Confirmar reversión</button></div></form></DetailDialog>}
  </>
}

function DocumentsWorkspace(props: Context & { record?: string }) {
  const { business, module, record } = props
  const [params] = useSearchParams(), orderId = params.get('order') ?? ''
  const resource = module.code as Resource, config = settings[resource]
  const doc = useQuery({ queryKey: ['business', business, resource, 'detail', record], enabled: !!record && record !== 'new',
    queryFn: () => api<StockDoc>(businessApi(business, resource + '/' + record + '/')) })
  const source = useQuery({ queryKey: ['business', business, config.orderResource, 'detail', orderId],
    enabled: record === 'new' && !!orderId && !!config.orderResource,
    queryFn: () => api<Order>(businessApi(business, config.orderResource + '/' + orderId + '/')) })
  if (!record) return <StockList {...props} />
  if (record === 'new') {
    if (!module.can_edit) return <Empty>Operación no disponible.</Empty>
    if (orderId && source.isPending) return <Loading />
    if (source.isError) return <ErrorMessage error={source.error} />
    return <StockForm {...props} source={source.data} />
  }
  if (doc.isPending) return <Loading />
  if (doc.isError) return <ErrorMessage error={doc.error} />
  if (params.get('edit') && doc.data.status === 'draft' && module.can_edit) return <StockForm {...props} doc={doc.data} />
  return <StockDetail {...props} doc={doc.data} />
}

function LocationWorkspace({ business, module, modules, record }: Context & { record?: string }) {
  const [params] = useSearchParams()
  const root = businessPath(business, module.code)
  const tab = record === 'new' ? 'locations' : params.get('tab') ?? 'stock'
  const selectedPath = record && record !== 'new' ? root + '/' + record : root
  const tabs = [
    { key: 'stock', label: 'Existencias' },
    { key: 'movements', label: 'Historial de existencias' },
    { key: 'locations', label: 'Almacenes' },
  ]
  return <><div className="page-heading"><div><h1>{module.label}</h1></div>
    <div className="document-actions">{modules.some(item => item.code === 'inventory_items') && <Link className="button secondary" to={businessPath(business, 'inventory_items') + '?tab=valuation'}>Ver valoración</Link>}
    {module.can_edit && tab !== 'locations' && <Link className="button secondary" to={root + '/new?tab=locations'}><Plus /> Crear almacén</Link>}</div></div>
    <nav className="finance-tabs" aria-label="Secciones">{tabs.map(item => <Link key={item.key}
      className={item.key === tab ? 'selected' : ''} aria-current={item.key === tab?'page':undefined} to={(item.key === 'locations' ? root : selectedPath) + '?tab=' + item.key}>{item.label}</Link>)}</nav>
    {tab === 'locations' ? <CatalogPanel business={business} module={module} spec={catalogSpecs.inventory_locations} record={record} tab="locations" /> :
      <StockBalances key={tab} business={business} record={record === 'new' ? undefined : record} history={tab === 'movements'} />}
  </>
}

export function StockWorkspace(props: Context & { record?: string }) {
  return props.module.code === 'inventory_locations' ? <LocationWorkspace {...props} /> : <DocumentsWorkspace {...props} />
}
