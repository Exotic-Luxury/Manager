import { ChevronLeft, ChevronRight, Magnifier, Plus, Printer, TrashBin } from '@gravity-ui/icons'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { lazy, Suspense, useState, type FormEvent } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { api, businessApi, businessPath, formatAmount, formatDate, formatDecimal, type Module, type Page } from '../shared/api'
import type { components } from '../shared/generated'
import { DetailDialog, Empty, ErrorMessage, Loading, Pager } from '../shared/ui'
import { AttachmentPanel } from './attachments'
import { DocumentCustomFields, DocumentFieldDisplay, LineFieldDisplay, useCustomDocumentValues } from './custom-fields'
import { DocumentHeader, DocumentFooter, DocumentPDFLink, DocumentEmailPanel, PresentationEditor, usePresentation } from './document-preferences'
import { config } from './trade-config'
import { RelationControl, type Row } from './catalogs'
import { KitPicker } from './kits'
import { InvoiceStockLinks } from './stock-invoice-links'

const NoteCredit=lazy(()=>import('./note-credit').then(module=>({default:module.NoteCredit})))

type Schema = components['schemas']
type Order = Schema['PurchaseOrder'] | Schema['SalesOrder']
type Quote = Schema['SalesQuote'] | Schema['PurchaseQuote']
type Invoice = Schema['SalesInvoice'] | Schema['PurchaseInvoice']
type Cash = Schema['Payment'] | Schema['Receipt']
type Note = Schema['CreditNote'] | Schema['DebitNote']
type TradeDocument = Quote | Order | Invoice | Note | Cash
type TradeResource = keyof typeof config
type Context = { business: string; businessName?: string; module: Module; modules?: Module[] }
type Commercial = Quote | Order | Invoice | Note
type CommercialLine = Schema['CommercialLineOutput'] & Partial<Pick<Schema['OrderLineOutput'], 'remaining_quantity' | 'billed_quantity' | 'remaining_discount_amount' | 'fulfilled_quantity' | 'pending_fulfillment_quantity'>> & { purchase_order_line_id?: string | null; sales_order_line_id?: string | null; return_invoice_line_id?: string | null }
type LineForm = {
  key: string; line_id?: string; project_id: string; inventory_item_id: string; non_inventory_item_id: string; account_id: string; tax_code_id: string
  order_line_id: string; return_invoice_line_id: string; description: string; quantity: string; unit_price: string; discount_percent: string; discount_amount: string
}
type LandedCostForm = {key:string; description:string; amount:string; tax_code_id:string}
type DirectForm = { key: string; line_id?: string; project_id: string; account_id: string; description: string; amount: string }
type AllocationForm = { key: string; invoice_id: string; amount: string; invoice_amount: string }


const isCash = (doc: TradeDocument): doc is Cash => 'allocations' in doc
const isOrder = (doc: TradeDocument): doc is Order => 'billing_status' in doc
const isQuote = (doc: TradeDocument): doc is Quote => 'linked_orders' in doc
const isInvoice = (doc: TradeDocument): doc is Invoice => 'payment_status' in doc
const isNote = (doc: TradeDocument): doc is Note => 'available_credit' in doc
const isNoteResource = (resource: string) => resource === 'credit_notes' || resource === 'debit_notes'
const isCashResource = (resource: string) => resource === 'payments' || resource === 'receipts'
const isOrderResource = (resource: string) => resource === 'purchase_orders' || resource === 'sales_orders'
const isQuoteResource = (resource: string) => resource === 'purchase_quotes' || resource === 'sales_quotes'
const isInvoiceResource = (resource: string) => resource === 'purchase_invoices' || resource === 'sales_invoices'
const isSaleResource = (resource: string) => resource.startsWith('sales_') || resource === 'receipts' || resource === 'credit_notes'
const commercialSide = (resource: string) => isSaleResource(resource) ? 'sales' : 'purchase'
const orderResource = (resource: string) => commercialSide(resource) + '_orders'
const quoteResource = (resource: string) => commercialSide(resource) + '_quotes'
const orderField = (resource: string) => commercialSide(resource) + '_order_id'
const isPreInvoice = (doc: TradeDocument): doc is Order | Quote => isOrder(doc) || isQuote(doc)
const docQuote = (doc?: Commercial) => doc && 'quote_id' in doc ? doc.quote_id ?? '' : ''
const docOrder = (doc?: Commercial) => doc && 'purchase_order_id' in doc ? doc.purchase_order_id ?? '' :
  doc && 'sales_order_id' in doc ? doc.sales_order_id ?? '' : ''

const today = () => new Date().toLocaleDateString('sv-SE', { timeZone: 'America/Bogota' })
const nullId = (value: string) => value || null
const label = (value: string) => ({ draft:'Borrador', issued:'Emitido', cancelled:'Cancelado', posted:'Contabilizado', reversed:'Revertido',
  unpaid:'Pendiente de pago', partial:'Parcial', paid:'Pagado', billed:'Facturado', pending:'Pendiente de facturar' }[value] ?? value)

function Status({ value }: { value: string }) {
  return <span className={'status-tag ' + (['posted','issued','paid','billed'].includes(value) ? 'active' : value)}>{label(value)}</span>
}
const money = (value?: string | null) => formatDecimal(value ?? '0')
const ledgerPath = (business: string, id: string) => businessPath(business, 'ledger/'+id)+'?tab=postings'
const invoiceResource = (resource: string) => isSaleResource(resource) ? 'sales_invoices' : 'purchase_invoices'

function TradeList({ business, module }: Context) {
  const [params, setParams] = useSearchParams()
  const [reference, setReference] = useState(params.get('reference') ?? '')
  const [status, setStatus] = useState(params.get('status') ?? '')
  const [from, setFrom] = useState(params.get('date_from') ?? '')
  const [to, setTo] = useState(params.get('date_to') ?? '')
  const page = Number(params.get('page') ?? 1) || 1
  const path = (id?: string) => businessPath(business, module.code + (id ? '/'+id : ''))
  const query = useQuery({ queryKey:['business',business,module.code,'list',params.toString()],
    queryFn:() => api<Page<TradeDocument>>(businessApi(business, module.code + '/?' + params)) })
  const isOrderModule = isOrderResource(module.code)
  const quoteModule = isQuoteResource(module.code)
  const preInvoice = isOrderModule || quoteModule
  const workflow = params.get('workflow') ?? ''
  const linked = ['quote_id','purchase_order_id','sales_order_id','invoice_id'].some(key=>params.has(key))
  const cashModule = isCashResource(module.code)
  const apply = (event: FormEvent) => {
    event.preventDefault()
    const next=new URLSearchParams(params)
    for(const [key,value] of Object.entries({reference,status,date_from:from,date_to:to})) {
      if(value) next.set(key,value); else next.delete(key)
    }
    next.delete('page');setParams(next)
  }
  return <>
    <div className="page-heading">
      <div><p className="section-label">{module.group}</p><h1>{module.label}</h1></div>
      {module.can_edit && <Link className="button primary" to={path('new')}><Plus/> {!cashModule?'Nueva':'Nuevo'} {config[module.code as TradeResource].singular}</Link>}
    </div>
    <div className={isInvoiceResource(module.code) ? 'panel commercial-list invoice-list' : 'panel commercial-list'}>
      {preInvoice&&<nav className="work-filters" aria-label="Estado del flujo">
        <button className={!workflow?'selected':''} aria-pressed={!workflow} onClick={()=>{const next=new URLSearchParams(params);next.delete('workflow');next.delete('page');setParams(next)}}>Todos</button>
        <button className={workflow?'selected':''} aria-pressed={!!workflow} onClick={()=>{const next=new URLSearchParams(params);next.set('workflow',quoteModule?'unconverted':'open');next.delete('status');next.delete('page');setStatus('');setParams(next)}}>{quoteModule?'Vigentes sin vincular':'Pendientes de facturar'}</button>
      </nav>}
      {linked&&<div className="linked-filter"><span>Documentos vinculados</span><button className="button plain" onClick={()=>{const next=new URLSearchParams(params);for(const key of ['quote_id','purchase_order_id','sales_order_id','invoice_id','page'])next.delete(key);setParams(next)}}>Mostrar todos</button></div>}
      <form className="table-toolbar" onSubmit={apply}>
        <label className="field search-field"><span>Referencia exacta</span><div className="input-icon"><Magnifier/><input value={reference} maxLength={255} onChange={e=>setReference(e.target.value)}/></div></label>
        <label className="field"><span>Estado</span><select value={status} onChange={e=>setStatus(e.target.value)}><option value="">Todos</option>{(preInvoice?['draft','issued','cancelled']:['draft','posted','reversed']).map(s=><option key={s} value={s}>{label(s)}</option>)}</select></label>
        <label className="field"><span>Desde</span><input type="date" value={from} onChange={e=>setFrom(e.target.value)}/></label>
        <label className="field"><span>Hasta</span><input type="date" value={to} onChange={e=>setTo(e.target.value)}/></label>
        <button className="button secondary">Buscar</button>
        {params.size>0 && <button type="button" className="button plain" onClick={()=>{setReference('');setStatus('');setFrom('');setTo('');setParams({})}}>Limpiar</button>}
      </form>
      {query.isPending?<Loading/>:query.isError?<ErrorMessage error={query.error}/>:<>
        <div className="table-scroll" tabIndex={0} role="region" aria-label={module.label}>
          <table role="table" aria-label={module.label}>
            <thead><tr>
              <th scope="col">Referencia</th><th scope="col">Fecha</th><th scope="col">Tercero / concepto</th>
              <th scope="col">Estado</th><th scope="col" className="numeric">Importe</th>
              {!cashModule&&<th scope="col" className={isInvoiceResource(module.code) || isNoteResource(module.code) ? 'numeric' : undefined}>
                {quoteModule?'Vinculación':isOrderModule?'Facturación':isNoteResource(module.code)?'Saldo a favor':'Saldo pendiente'}
              </th>}
              <th scope="col" aria-label="Abrir documento"></th>
            </tr></thead>
        <tbody>{query.data.results.map(row=><tr key={row.id}>
          <td className="document-ref">{row.reference||'Borrador'}</td><td className="document-date">{formatDate(row.document_date||'—')}</td>
          <td className="document-party"><Link className="record-link" to={path(row.id)}>{row.party_name||row.description||row.reference||'Ver registro'}</Link>{row.party_name&&row.description&&<div className="muted text-xs">{row.description}</div>}</td>
          <td className="document-status"><Status value={row.status}/></td>
          <td className="numeric document-amount" data-label="Importe">{formatAmount(row.total)} <small>{row.currency_code}</small></td>
          {isQuote(row)&&<td>{row.status==='issued'?(row.linked_orders+row.linked_invoices>0?'Vinculada':'Sin vincular'):'—'}</td>}
          {isOrder(row)&&<td><Status value={row.billing_status}/></td>}
          {isNote(row)&&<td className="numeric">{formatAmount(row.available_credit)} {row.currency_code}</td>}
          {isInvoice(row)&&<td className="numeric document-due" data-label="Saldo pendiente">
            {formatAmount(row.outstanding)} <small>{row.currency_code}</small>
            <div className="muted text-xs">{label(row.payment_status)}</div>
          </td>}
          <td className="document-open"><Link className="icon-button" aria-label={'Abrir '+(row.reference||row.party_name||'borrador')} to={path(row.id)}><ChevronRight/></Link></td>
        </tr>)}</tbody></table></div>
        {!query.data.results.length&&<Empty>No hay documentos para los filtros seleccionados.</Empty>}
        <Pager data={query.data} page={page} setPage={n=>{const next=new URLSearchParams(params);next.set('page',String(n));setParams(next)}}/>
      </>}
    </div>
  </>
}

function TextField({ label: title, value, onChange, required=false, type='text' }: { label:string;value:string;onChange:(value:string)=>void;required?:boolean;type?:string }) {
  return <label className="field"><span>{title}</span><input type={type} value={value} required={required} onChange={e=>onChange(e.target.value)}/></label>
}
function DecimalField({ label: title,value,onChange,required=true }: {label:string;value:string;onChange:(v:string)=>void;required?:boolean}) {
  return <label className="field"><span>{title}</span><input inputMode="decimal" value={value} required={required} onChange={e=>onChange(e.target.value)}/></label>
}
function blankLine():LineForm {
  return {key:crypto.randomUUID(),project_id:'',inventory_item_id:'',non_inventory_item_id:'',account_id:'',tax_code_id:'',order_line_id:'',return_invoice_line_id:'',
    description:'',quantity:'1',unit_price:'0',discount_percent:'0',discount_amount:'0'}
}
function copyLine(line:CommercialLine, fromOrder=false, existing=false):LineForm {
  return {key:crypto.randomUUID(), ...(existing?{line_id:line.id}:{}), project_id:line.project_id??'', inventory_item_id:line.inventory_item_id??'',non_inventory_item_id:line.non_inventory_item_id??'',
    account_id:line.account_id??'',tax_code_id:line.tax_code_id??'',order_line_id:fromOrder?line.id:line.sales_order_line_id??line.purchase_order_line_id??'',return_invoice_line_id:line.return_invoice_line_id??'',
    description:line.description,quantity:money(fromOrder?line.remaining_quantity??line.quantity:line.quantity),unit_price:money(line.unit_price),
    discount_percent:money(line.discount_percent),discount_amount:money(fromOrder?line.remaining_discount_amount??line.discount_amount:line.discount_amount)}
}
function orderLines(order:Order):LineForm[] {
  return order.lines.filter(line=>money(line.remaining_quantity)!=='0').map(line=>copyLine(line,true))
}
function commercialPayload(line:LineForm, resource:TradeResource) {
  return {line_id:line.line_id??null,project_id:nullId(line.project_id),inventory_item_id:nullId(line.inventory_item_id),non_inventory_item_id:nullId(line.non_inventory_item_id),
    account_id:nullId(line.account_id),tax_code_id:nullId(line.tax_code_id),description:line.description,quantity:line.quantity,
    unit_price:line.unit_price,discount_percent:line.discount_percent||'0',discount_amount:line.discount_amount||'0',
    ...(isInvoiceResource(resource)?{[commercialSide(resource)+'_order_line_id']:nullId(line.order_line_id)}:{}),
    ...(isNoteResource(resource)?{return_invoice_line_id:nullId(line.return_invoice_line_id)}:{})}
}
function HeaderForm({ business, resource, form, set }: {business:string;resource:TradeResource;form:HeaderState;set:(field:keyof HeaderState,value:string)=>void}) {
  const settings=config[resource]
  return <div className="form-grid trade-header-grid">
    <TextField label="Referencia" value={form.reference} onChange={v=>set('reference',v)}/>
    <TextField label="Fecha" required type="date" value={form.document_date} onChange={v=>set('document_date',v)}/>
    <RelationControl business={business} endpoint={settings.partyResource} label={settings.party} required={!isCashResource(resource)} value={form.party_id}
      filter={r=>r.is_active!==false} onChange={(v,row)=>{set('party_id',v);if(row?.currency_id)set('currency_id',String(row.currency_id))}}/>
    <RelationControl business={business} endpoint="currencies" label="Moneda" required value={form.currency_id} filter={r=>r.is_active!==false} onChange={v=>set('currency_id',v)}/>
    <TextField label="Concepto" value={form.description} onChange={v=>set('description',v)}/>
    <RelationControl business={business} endpoint="divisions" label="División" value={form.division_id} onChange={v=>set('division_id',v)} filter={r=>r.is_active!==false}/>
  </div>
}
type HeaderState={reference:string;description:string;document_date:string;party_id:string;currency_id:string;division_id:string}
function initialHeader(doc?:TradeDocument, prefill?:TradeDocument):HeaderState {
  return {reference:doc?.reference??'',description:doc?.description??'',document_date:doc?.document_date??(prefill?.document_date&&prefill.document_date>today()?prefill.document_date:today()),
    party_id:doc?.party_id??prefill?.party_id??'',currency_id:doc?.currency_id??prefill?.currency_id??'',division_id:doc?.division_id??prefill?.division_id??''}
}
function headerPayload(form:HeaderState) {
  return {...form,party_id:nullId(form.party_id),division_id:nullId(form.division_id)}
}
function useSave(business:string, module:Module, record?:TradeDocument) {
  const nav=useNavigate(),qc=useQueryClient()
  const [error,setError]=useState<unknown>()
  const [busy,setBusy]=useState(false)
  const [key]=useState(()=>crypto.randomUUID())
  const save=async(payload:unknown)=>{
    setBusy(true);setError(undefined)
    try {
      const doc=await api<TradeDocument>(businessApi(business,module.code+(record?'/'+record.id+'/':'/')),{
        method:record?'PATCH':'POST',headers:record?{'If-Match':'"'+record.version+'"'}:{'Idempotency-Key':key},body:JSON.stringify(payload)})
      await qc.invalidateQueries({queryKey:['business',business]})
      nav(businessPath(business,module.code+'/'+doc.id))
    } catch(e) {setError(e)} finally {setBusy(false)}
  }
  return {save,busy,error}
}

function CommercialForm({ business,module,modules=[],doc,prefill,quotePrefill,notePrefill }:Context&{doc?:Commercial;prefill?:Order;quotePrefill?:Quote;notePrefill?:Invoice}) {
  const resource=module.code as TradeResource
  const orderModule=isOrderResource(resource),quoteModule=isQuoteResource(resource),preInvoice=orderModule||quoteModule,invoiceModule=isInvoiceResource(resource),noteModule=isNoteResource(resource)
  const back=businessPath(business,module.code+(doc?'/'+doc.id:''))
  const [form,setForm]=useState(()=>initialHeader(doc,prefill??quotePrefill??notePrefill))
  const [due,setDue]=useState(doc&&'due_date' in doc?doc.due_date??'':'')
  const [physicalLocation,setPhysicalLocation]=useState(doc&&(isInvoice(doc)||isNote(doc))?doc.physical_location_id??'':'')
  const stockResource=isSaleResource(resource)?'delivery_notes':'goods_receipts'
  const canAutoStock=modules.some(item=>item.code==='inventory_locations')&&(noteModule?modules.some(item=>item.code==='inventory_items'):modules.some(item=>item.code===stockResource&&item.can_edit))
  const [expected,setExpected]=useState(doc&&'expected_date' in doc?doc.expected_date??'':'')
  const [taxIncluded,setTaxIncluded]=useState(doc?.amount_includes_tax??prefill?.amount_includes_tax??quotePrefill?.amount_includes_tax??notePrefill?.amount_includes_tax??false)
  const [withholdingPercent,setWithholdingPercent]=useState(money(doc?.withholding_percent??prefill?.withholding_percent??quotePrefill?.withholding_percent))
  const [withholdingAmount,setWithholdingAmount]=useState(money(doc?.withholding_amount??quotePrefill?.withholding_amount))
  const [withholdingAccount,setWithholdingAccount]=useState(doc?.withholding_account_id??prefill?.withholding_account_id??quotePrefill?.withholding_account_id??'')
  const [noteInvoice,setNoteInvoice]=useState(doc&&isNote(doc)?doc.invoice_id??'':notePrefill?.id??'')
  const [orderId,setOrderId]=useState(docOrder(doc)||prefill?.id||'')
  const [quoteId,setQuoteId]=useState(docQuote(doc)||quotePrefill?.id||'')
  const [landedCosts,setLandedCosts]=useState<LandedCostForm[]>(()=>doc&&'landed_costs' in doc?doc.landed_costs.map(cost=>({key:cost.id,description:cost.description,amount:money(cost.amount),tax_code_id:cost.tax_code_id??''})):[])
  const [lines,setLines]=useState<LineForm[]>(()=>doc?.lines.length?doc.lines.map(line=>copyLine(line,false,true)):prefill?orderLines(prefill):quotePrefill?quotePrefill.lines.map(line=>copyLine(line)):[blankLine()])
  const orderQuery=useQuery({queryKey:['business',business,orderResource(resource),'detail',orderId],
    queryFn:()=>api<Order>(businessApi(business,orderResource(resource)+'/'+orderId+'/')),enabled:invoiceModule&&!!orderId})
  const quoteQuery=useQuery({queryKey:['business',business,quoteResource(resource),'detail',quoteId],
    queryFn:()=>api<Quote>(businessApi(business,quoteResource(resource)+'/'+quoteId+'/')),enabled:!quoteModule&&!!quoteId})
  const noteQuery=useQuery({queryKey:['business',business,invoiceResource(resource),'detail',noteInvoice],enabled:noteModule&&!!noteInvoice,
    queryFn:()=>api<Invoice>(businessApi(business,invoiceResource(resource)+'/'+noteInvoice+'/'))})
  const {save,busy,error}=useSave(business,module,doc)
  const set=(name:keyof HeaderState,value:string)=>setForm(previous=>({...previous,[name]:value}))
  const update=(key:string,patch:Partial<LineForm>)=>setLines(previous=>previous.map(line=>line.key===key?{...line,...patch}:line))
  function pickItem(line:LineForm,inventory:boolean,value:string,row?:Row) {
    const patch:Partial<LineForm>=inventory?{inventory_item_id:value,non_inventory_item_id:''}:{non_inventory_item_id:value,inventory_item_id:'',return_invoice_line_id:''}
    if(row) {
      patch.description=String(row.name??'')
      patch.unit_price=money(String(row[isSaleResource(resource)?'sales_price':'purchase_price']??'0'))
      patch.tax_code_id=String(row.tax_code_id??'')
      patch.account_id=String(row[isSaleResource(resource)?'sales_account_id':inventory?'inventory_account_id':'purchase_account_id']??'')
    }
    update(line.key,patch)
  }
  return <>
    <Link className="back-link no-print" to={back}><ChevronLeft/> {module.label}</Link>
    <div className="page-heading"><div><h1>{doc?'Editar':'Nueva'} {config[resource].singular}</h1><p className="muted">Los importes e impuestos definitivos se calculan al guardar.</p></div></div>
    <form className="panel document-form" onSubmit={e=>{e.preventDefault();void save({...headerPayload(form),amount_includes_tax:taxIncluded,withholding_percent:withholdingPercent||'0',withholding_amount:withholdingAmount||'0',withholding_account_id:nullId(withholdingAccount),
      ...(preInvoice?{expected_date:expected||null}:invoiceModule?{due_date:due||null,physical_location_id:physicalLocation||null}:{}),...(!quoteModule&&!noteModule?{quote_id:quoteId||null}:{}),...(noteModule?{invoice_id:noteInvoice||null,physical_location_id:physicalLocation||null}:{}),...(invoiceModule?{[orderField(resource)]:orderId||null}:{}),lines:lines.map(line=>commercialPayload(line,resource)),...(resource==='purchase_invoices'?{landed_costs:landedCosts.map(cost=>({description:cost.description,amount:cost.amount,tax_code_id:nullId(cost.tax_code_id)}))}:{})})}}>
      {error!==undefined&&<ErrorMessage error={error}/>}
      <fieldset disabled={busy}>
        <HeaderForm business={business} resource={resource} form={form} set={set}/>
        <div className="form-grid trade-header-grid mt-5">
          {preInvoice?<TextField label={quoteModule?'Válida hasta':'Entrega prevista'} type="date" value={expected} onChange={setExpected}/>:invoiceModule?<TextField label="Vencimiento" type="date" value={due} onChange={setDue}/>:null}
          {(invoiceModule||noteModule)&&canAutoStock&&(physicalLocation||lines.some(line=>line.inventory_item_id))&&<RelationControl business={business} endpoint="inventory_locations" label={noteModule?'Almacén de devolución física':isSaleResource(resource)?'Almacén de entrega simultánea':'Almacén de recepción simultánea'} value={physicalLocation} onChange={setPhysicalLocation} filter={row=>row.is_active!==false}/>}
          {invoiceModule&&<RelationControl business={business} endpoint={orderResource(resource)} label={isSaleResource(resource)?'Orden de venta':'Orden de compra'} value={orderId}
            filter={r=>r.status==='issued'&&(!form.party_id||r.party_id===form.party_id)&&(!form.currency_id||r.currency_id===form.currency_id)}
            onChange={(v,row)=>{setOrderId(v);setQuoteId('');setLines(previous=>previous.map(line=>({...line,order_line_id:''})));if(row){set('party_id',String(row.party_id??''));set('currency_id',String(row.currency_id??''));setTaxIncluded(Boolean(row.amount_includes_tax))}}}/>}
          {noteModule&&<RelationControl business={business} endpoint={invoiceResource(resource)} label="Factura vinculada (opcional)" value={noteInvoice}
            filter={r=>r.status==='posted'&&(!form.party_id||r.party_id===form.party_id)&&(!form.currency_id||r.currency_id===form.currency_id)}
            onChange={(v,row)=>{setNoteInvoice(v);setLines(previous=>previous.map(line=>line.return_invoice_line_id?blankLine():line));if(row){set('party_id',String(row.party_id??''));set('currency_id',String(row.currency_id??''));setTaxIncluded(Boolean(row.amount_includes_tax))}}}/>}
          {noteModule&&noteQuery.data&&<button type="button" className="button secondary self-end" onClick={()=>setLines(noteQuery.data.lines.map(line=>({...copyLine(line),return_invoice_line_id:line.inventory_item_id?line.id:''})))}>{noteQuery.data.lines.some(line=>line.inventory_item_id)?'Cargar líneas de factura':'Cargar líneas de servicios'}</button>}
          {!quoteModule&&!noteModule&&<RelationControl business={business} endpoint={quoteResource(resource)} label="Cotización de origen" value={quoteId}
            filter={r=>r.status==='issued'&&(!form.party_id||r.party_id===form.party_id)&&(!form.currency_id||r.currency_id===form.currency_id)}
            onChange={(v,row)=>{setQuoteId(v);if(row){set('party_id',String(row.party_id??''));set('currency_id',String(row.currency_id??''));setTaxIncluded(Boolean(row.amount_includes_tax))}}}/>}
          {!quoteModule&&!noteModule&&quoteId&&!orderId&&<button type="button" className="button secondary self-end" disabled={!quoteQuery.data} onClick={()=>quoteQuery.data&&setLines(quoteQuery.data.lines.map(line=>copyLine(line)))}>Cargar líneas de cotización</button>}
          <label className="checkbox-line"><input type="checkbox" checked={taxIncluded} onChange={e=>setTaxIncluded(e.target.checked)}/> Precios incluyen impuestos</label>
          <DecimalField label="Retención %" value={withholdingPercent} onChange={v=>{setWithholdingPercent(v);setWithholdingAmount('0')}}/>
          <DecimalField label="Retención fija" value={withholdingAmount} onChange={v=>{setWithholdingAmount(v);setWithholdingPercent('0')}}/>
          <RelationControl business={business} endpoint="ledger/accounts" label="Cuenta de retención" value={withholdingAccount}
            filter={r=>r.role==='tax'&&r.is_active!==false} onChange={setWithholdingAccount}/>
          {invoiceModule&&orderId&&<button type="button" className="button secondary self-end" disabled={!orderQuery.data} onClick={()=>orderQuery.data&&setLines(orderLines(orderQuery.data))}>Cargar líneas pendientes</button>}
        </div>
        <div className="document-section-heading"><h2>Líneas</h2><button type="button" className="button secondary" onClick={()=>setLines(prev=>[...prev,blankLine()])}><Plus/> Agregar línea</button></div>
        {isSaleResource(resource)&&!noteModule&&!orderId&&modules.some(item=>item.code==='inventory_kits')&&modules.some(item=>item.code==='inventory_items')&&<KitPicker business={business} onExpand={expanded=>setLines(previous=>[
          ...previous.filter(line=>line.description||line.inventory_item_id||line.non_inventory_item_id||line.account_id||line.line_id||line.unit_price!=='0'),
          ...expanded.map(line=>({...blankLine(),description:line.description,quantity:money(line.quantity),unit_price:money(line.unit_price),inventory_item_id:line.inventory_item_id??'',account_id:line.account_id,tax_code_id:line.tax_code_id??''}))
        ])}/>}
        {lines.map((line,index)=><div className="document-line" key={line.key}>
          <div className="line-heading"><strong>Línea {index+1}</strong><button type="button" className="icon-button" aria-label={'Eliminar línea '+(index+1)} onClick={()=>setLines(prev=>prev.filter(item=>item.key!==line.key))}><TrashBin/></button></div>
          <div className="document-line-grid">
            {invoiceModule&&orderId&&<label className="field"><span>Línea de orden {index+1}</span><select required value={line.order_line_id} onChange={e=>{
              const found=orderQuery.data?.lines.find(x=>x.id===e.target.value)
              if(found){const copied=copyLine(found,true);update(line.key,{...copied,key:line.key})}else update(line.key,{order_line_id:''})
            }}><option value="">Seleccionar</option>{orderQuery.data?.lines.map(row=><option key={row.id} value={row.id}>{row.description||row.item_code} · {money(row.remaining_quantity)} pendiente</option>)}</select></label>}
            {noteModule&&noteQuery.data?.lines.some(row=>row.inventory_item_id)&&<label className="field"><span>Línea de mercancía devuelta {index+1}</span><select value={line.return_invoice_line_id} onChange={event=>{const original=noteQuery.data?.lines.find(row=>row.id===event.target.value);if(original)update(line.key,{...copyLine(original),key:line.key,return_invoice_line_id:original.id});else update(line.key,{inventory_item_id:'',return_invoice_line_id:''})}}><option value="">Seleccionar</option>{noteQuery.data.lines.filter(row=>row.inventory_item_id).map(row=><option value={row.id} key={row.id}>{row.description||row.item_code} · {money(row.quantity)}</option>)}</select></label>}
            {!noteModule&&<RelationControl business={business} endpoint="inventory_items" label={'Producto de inventario '+(index+1)} value={line.inventory_item_id}
              filter={r=>r.is_active!==false} onChange={(v,row)=>pickItem(line,true,v,row)}
              labelFor={r=>[r.item_code,r.name].filter(Boolean).join(' · ')}/>}
            <RelationControl business={business} endpoint="non_inventory_items" label={'Producto o servicio '+(index+1)} value={line.non_inventory_item_id}
              filter={r=>r.is_active!==false} onChange={(v,row)=>pickItem(line,false,v,row)}/>
            {modules.some(item=>item.code==='projects')&&<RelationControl business={business} endpoint="projects" label={'Proyecto '+(index+1)} value={line.project_id} onChange={value=>update(line.key,{project_id:value})} filter={row=>row.is_active!==false}/>}
            <TextField label={'Descripción '+(index+1)} value={line.description} onChange={v=>update(line.key,{description:v})}/>
            {!preInvoice&&<RelationControl business={business} endpoint="ledger/accounts" label={'Cuenta '+(index+1)} value={line.account_id}
              filter={r=>r.is_active!==false&&(isSaleResource(resource)?r.group_kind==='income':r.group_kind==='asset'||r.group_kind==='expense')&&(r.role==='general'||((!noteModule||!!line.inventory_item_id)&&r.role==='inventory'))}
              onChange={v=>update(line.key,{account_id:v})}/>}
            <DecimalField label={'Cantidad '+(index+1)} value={line.quantity} onChange={v=>update(line.key,{quantity:v})}/>
            <DecimalField label={'Precio unitario '+(index+1)} value={line.unit_price} onChange={v=>update(line.key,{unit_price:v})}/>
            <DecimalField label={'Descuento % '+(index+1)} value={line.discount_percent} onChange={v=>update(line.key,{discount_percent:v,discount_amount:'0'})}/>
            <DecimalField label={'Descuento fijo '+(index+1)} value={line.discount_amount} onChange={v=>update(line.key,{discount_amount:v,discount_percent:'0'})}/>
            <RelationControl business={business} endpoint="taxes/codes" label={'Impuesto '+(index+1)} value={line.tax_code_id} filter={r=>r.is_active!==false}
              onChange={v=>update(line.key,{tax_code_id:v})}/>
          </div>
        </div>)}
        {!lines.length&&<Empty>Agregue una línea para emitir o contabilizar el documento.</Empty>}
        {resource==='purchase_invoices'&&<section className="form-panel"><div className="document-section-heading"><h2>Costos adicionales de adquisición</h2><button type="button" className="button secondary" onClick={()=>setLandedCosts(previous=>[...previous,{key:crypto.randomUUID(),description:'',amount:'0',tax_code_id:''}])}><Plus/> Agregar costo</button></div>
          <p className="muted small">Distribuye el costo entre las partidas de inventario según su valor antes de impuestos.</p>
          {landedCosts.map((cost,index)=><div className="document-line-grid" key={cost.key}><TextField label={'Concepto de costo '+(index+1)} value={cost.description} onChange={value=>setLandedCosts(previous=>previous.map(row=>row.key===cost.key?{...row,description:value}:row))}/>
            <DecimalField label={'Importe de costo '+(index+1)} value={cost.amount} onChange={value=>setLandedCosts(previous=>previous.map(row=>row.key===cost.key?{...row,amount:value}:row))}/>
            <RelationControl business={business} endpoint="taxes/codes" label={'Impuesto del costo '+(index+1)} value={cost.tax_code_id} onChange={value=>setLandedCosts(previous=>previous.map(row=>row.key===cost.key?{...row,tax_code_id:value}:row))}/>
            <button type="button" className="icon-button self-end" aria-label={'Eliminar costo '+(index+1)} onClick={()=>setLandedCosts(previous=>previous.filter(row=>row.key!==cost.key))}><TrashBin/></button></div>)}
        </section>}

      </fieldset>
      <div className="form-actions justify-end"><Link className="button secondary" to={back}>Cancelar</Link><button className="button primary" disabled={busy}>{busy?'Guardando…':'Guardar borrador'}</button></div>
    </form>
  </>
}

function CashForm({business,module,modules=[],doc,prefill,advancePrefill}:Context&{doc?:Cash;prefill?:Invoice;advancePrefill?:Cash}) {
  const resource=module.code as TradeResource
  const back=businessPath(business,module.code+(doc?'/'+doc.id:''))
  const [form,setForm]=useState(()=>initialHeader(doc,prefill??advancePrefill))
  const [origin,setOrigin]=useState<'bank'|'advance'>(doc?.advance_from_id||advancePrefill?'advance':'bank')
  const [bank,setBank]=useState(doc?.bank_account_id??'')
  const [parent,setParent]=useState(doc?.advance_from_id??advancePrefill?.id??'')
  const [advance,setAdvance]=useState(money(doc?.advance_amount))
  const [lines,setLines]=useState<DirectForm[]>(()=>doc?.lines.map(l=>({key:crypto.randomUUID(),line_id:l.id,project_id:l.project_id??'',account_id:l.account_id,description:l.description,amount:money(l.amount)}))??[])
  const [allocations,setAllocations]=useState<AllocationForm[]>(()=>doc?.allocations.map(a=>({key:crypto.randomUUID(),invoice_id:a.invoice_id,amount:money(a.amount),invoice_amount:money(a.invoice_amount)}))
    ??(prefill?[{key:crypto.randomUUID(),invoice_id:prefill.id,amount:money(prefill.outstanding),invoice_amount:money(prefill.outstanding)}]:[]))
  const {save,busy,error}=useSave(business,module,doc)
  const set=(name:keyof HeaderState,value:string)=>setForm(previous=>({...previous,[name]:value}))
  const editLine=(key:string,patch:Partial<DirectForm>)=>setLines(p=>p.map(l=>l.key===key?{...l,...patch}:l))
  const editAllocation=(key:string,patch:Partial<AllocationForm>)=>setAllocations(p=>p.map(l=>l.key===key?{...l,...patch}:l))
  return <>
    <Link to={back} className="back-link"><ChevronLeft/> {module.label}</Link>
    <div className="page-heading"><div><h1>{doc?'Editar':'Nuevo'} {config[resource].singular}</h1><p className="muted">Asigna facturas, registra líneas directas o deja un anticipo.</p></div></div>
    <form className="panel document-form" onSubmit={e=>{e.preventDefault();void save({...headerPayload(form),
      bank_account_id:origin==='bank'?nullId(bank):null,advance_from_id:origin==='advance'?nullId(parent):null,
      advance_amount:origin==='bank'?advance||'0':'0',lines:origin==='bank'?lines.map(({key,...l})=>({...l,project_id:nullId(l.project_id)})):[],
      allocations:allocations.map(({key,...a})=>a)})}}>
      {error!==undefined&&<ErrorMessage error={error}/>}
      <fieldset disabled={busy}>
        <HeaderForm business={business} resource={resource} form={form} set={set}/>
        <div className="form-grid trade-header-grid mt-5">
          <label className="field"><span>Origen del movimiento</span><select value={origin} onChange={e=>setOrigin(e.target.value as 'bank'|'advance')}><option value="bank">Banco o caja</option><option value="advance">Aplicar anticipo existente</option></select></label>
          {origin==='bank'?<RelationControl business={business} endpoint="bank_and_cash_accounts" label="Banco o caja" required value={bank}
            filter={r=>r.is_active!==false&&(!form.currency_id||r.currency_id===form.currency_id)}
            onChange={(v,row)=>{setBank(v);if(row?.currency_id)set('currency_id',String(row.currency_id))}}/>:
            <RelationControl business={business} endpoint={resource} label="Anticipo disponible" required value={parent}
              filter={r=>r.status==='posted'&&money(String(r.available_advance??'0'))!=='0'&&(!form.party_id||r.party_id===form.party_id)&&(!form.currency_id||r.currency_id===form.currency_id)}
              onChange={(v,row)=>{setParent(v);if(row){set('party_id',String(row.party_id??''));set('currency_id',String(row.currency_id??''))}}}
              labelFor={r=>String(r.reference||r.id)+' · Disponible '+money(String(r.available_advance))}/>}
          {origin==='bank'&&<DecimalField label="Importe como anticipo" value={advance} onChange={setAdvance}/>}
        </div>
        <div className="document-section-heading"><h2>Asignaciones a facturas</h2><button className="button secondary" type="button" onClick={()=>setAllocations(p=>[...p,{key:crypto.randomUUID(),invoice_id:'',amount:'',invoice_amount:''}])}><Plus/> Agregar asignación</button></div>
        {allocations.map((a,index)=><div className="document-line" key={a.key}><div className="line-heading"><strong>Asignación {index+1}</strong><button type="button" className="icon-button" aria-label={'Eliminar asignación '+(index+1)} onClick={()=>setAllocations(p=>p.filter(x=>x.key!==a.key))}><TrashBin/></button></div>
          <div className="document-line-grid">
            <RelationControl business={business} endpoint={invoiceResource(resource)} label={'Factura '+(index+1)} value={a.invoice_id} required
              filter={r=>r.status==='posted'&&money(String(r.outstanding??'0'))!=='0'&&(!form.party_id||r.party_id===form.party_id)}
              onChange={(v,row)=>{if(row){set('party_id',String(row.party_id??''));const outstanding=money(String(row.outstanding??'0'));editAllocation(a.key,{invoice_id:v,invoice_amount:outstanding,amount:row.currency_id===form.currency_id?outstanding:''})}else editAllocation(a.key,{invoice_id:v})}}
              labelFor={r=>String(r.reference||r.id)+' · '+money(String(r.outstanding))+' '+String(r.currency_code??'')}/>
            <DecimalField label={'Importe movimiento '+(index+1)} value={a.amount} onChange={v=>editAllocation(a.key,{amount:v})}/>
            <DecimalField label={'Importe factura '+(index+1)} value={a.invoice_amount} onChange={v=>editAllocation(a.key,{invoice_amount:v})}/>
          </div></div>)}
        {!allocations.length&&<div className="muted empty-inline">No hay facturas asignadas.</div>}
        {origin==='bank'&&<>
          <div className="document-section-heading"><h2>Líneas directas</h2><button className="button secondary" type="button" onClick={()=>setLines(p=>[...p,{key:crypto.randomUUID(),project_id:'',account_id:'',description:'',amount:'0'}])}><Plus/> Agregar línea</button></div>
          {lines.map((l,index)=><div className="document-line" key={l.key}><div className="line-heading"><strong>Línea {index+1}</strong><button type="button" className="icon-button" aria-label={'Eliminar línea '+(index+1)} onClick={()=>setLines(p=>p.filter(x=>x.key!==l.key))}><TrashBin/></button></div>
            <div className="document-line-grid">
              <RelationControl business={business} endpoint="ledger/accounts" label={'Cuenta '+(index+1)} value={l.account_id} required
                filter={r=>r.is_active!==false&&(r.role==='general'||r.role==='tax')} onChange={v=>editLine(l.key,{account_id:v})}/>
              {modules.some(item=>item.code==='projects')&&<RelationControl business={business} endpoint="projects" label={'Proyecto '+(index+1)} value={l.project_id} onChange={value=>editLine(l.key,{project_id:value})} filter={row=>row.is_active!==false}/>}
              <TextField label={'Descripción '+(index+1)} value={l.description} onChange={v=>editLine(l.key,{description:v})}/>
              <DecimalField label={'Importe directo '+(index+1)} value={l.amount} onChange={v=>editLine(l.key,{amount:v})}/>
            </div></div>)}
          {!lines.length&&<div className="muted empty-inline">No hay líneas directas.</div>}
        </>}
      </fieldset>
      <div className="form-actions justify-end"><Link to={back} className="button secondary">Cancelar</Link><button className="button primary" disabled={busy}>{busy?'Guardando…':'Guardar borrador'}</button></div>
    </form>
  </>
}

function TradeDetail({business,businessName,module,modules=[],doc}:Context&{doc:TradeDocument}) {
  const navigate=useNavigate(),qc=useQueryClient()
  const [busy,setBusy]=useState(false),[error,setError]=useState<unknown>(),[reverse,setReverse]=useState(false)
  const [effectiveDate,setEffectiveDate]=useState(today()),[reason,setReason]=useState('')
  const path=businessPath(business,module.code)
  const resource=module.code as TradeResource
  const order=isOrder(doc),cash=isCash(doc),invoice=isInvoice(doc),note=isNote(doc),preInvoice=isPreInvoice(doc)
  const quote=isQuote(doc)
  const side=commercialSide(resource)
  const stockResource = side === 'sales' ? 'delivery_notes' : 'goods_receipts'
  const canRead=(code:string)=>modules.some(item=>item.code===code)
  const canWrite=(code:string)=>modules.some(item=>item.code===code&&item.can_edit)
  async function action(name:'issue'|'post'|'cancel'|'reverse'|'delete') {
    if(!window.confirm(name==='post'?'¿Contabilizar este documento?':name==='issue'?'¿Emitir este documento?':name==='reverse'?'¿Confirmar la reversión?':name==='cancel'?'¿Cancelar este documento?':'¿Eliminar este borrador?'))return
    setBusy(true);setError(undefined)
    try{
      await api(businessApi(business,resource+'/'+doc.id+'/'+(name==='delete'?'':name+'/')),{
        method:name==='delete'?'DELETE':'POST',headers:{'If-Match':'"'+doc.version+'"'},...(name==='delete'?{}:{body:JSON.stringify(name==='reverse'?{effective_date:effectiveDate,reason}:{})})})
      await qc.invalidateQueries({queryKey:['business',business]})
      setReverse(false)
      if(name==='delete')navigate(path)
    }catch(e){setError(e)}finally{setBusy(false)}
  }
  const presentation=usePresentation(business,resource,doc.id)
  const custom=useCustomDocumentValues(business,resource,doc.id)
  const commercialLines=!cash?doc.lines as CommercialLine[]:[]
  return <>
    <Link className="back-link no-print" to={path}><ChevronLeft/> {module.label}</Link>
    <div className="page-heading no-print"><div><h1>{doc.reference||'Borrador'}</h1><p className="muted">{config[resource].singular} · {doc.party_name||doc.description||'Sin tercero'}</p></div>
      <div className="document-actions"><button type="button" className="button secondary" onClick={()=>window.print()}><Printer/> Imprimir</button><DocumentPDFLink business={business} resource={resource} id={doc.id}/>
        {module.can_edit&&doc.status==='draft'&&<><Link className="button secondary" to={path+'/'+doc.id+'?edit=1'}>Editar</Link><button className="button primary" disabled={busy} onClick={()=>void action(preInvoice?'issue':'post')}>{order?'Emitir orden':quote?'Emitir cotización':'Contabilizar'}</button></>}
        {module.can_edit&&doc.status==='posted'&&<button className="button secondary" disabled={busy} aria-haspopup="dialog" onClick={()=>{setError(undefined);setReverse(true)}}>Revertir movimiento</button>}
      </div>
    </div>
    {!reverse&&error!==undefined&&<ErrorMessage error={error}/>}
    {!cash&&!note&&<section className="panel commercial-flow no-print" aria-label="Flujo comercial">
      <div className="flow-main">
        <p className="section-label">Flujo comercial</p>
        <div className="flow-steps" aria-label="Etapa del documento">
          {['Cotización','Orden','Factura'].map((step,index)=><span key={step} className={'flow-step '+((quote?0:order?1:2)===index?'current':'')}>{step}</span>)}
        </div>
        {order&&doc.status==='issued'&&<p className="muted">{doc.billing_status==='billed'?'Todas las líneas facturadas':doc.billing_status==='partial'?'Facturación parcial · quedan cantidades pendientes':'Orden emitida · pendiente de facturar'}</p>}
        {quote&&doc.status==='issued'&&<p className="muted">{doc.linked_orders+doc.linked_invoices>0?doc.linked_orders+' órdenes y '+doc.linked_invoices+' facturas vinculadas':doc.expected_date&&doc.expected_date<today()?'Cotización vencida':'Cotización disponible para vincular a una orden o factura'}</p>}
      </div>
      <div className="flow-links">
        {!quote&&docQuote(doc)&&canRead(quoteResource(resource))&&<Link className="button secondary" to={businessPath(business,quoteResource(resource)+'/'+docQuote(doc))}>Ver cotización de origen</Link>}
        {invoice&&docOrder(doc)&&canRead(orderResource(resource))&&<Link className="button secondary" to={businessPath(business,orderResource(resource)+'/'+docOrder(doc))}>Ver orden de origen</Link>}
        {quote&&canRead(side+'_orders')&&<Link className="button secondary" to={businessPath(business,side+'_orders')+'?quote_id='+doc.id}>Ver órdenes vinculadas</Link>}
        {(quote||order)&&canRead(side+'_invoices')&&<Link className="button secondary" to={businessPath(business,side+'_invoices')+'?'+(quote?'quote_id':orderField(resource))+'='+doc.id}>Ver facturas vinculadas</Link>}
        {quote&&doc.status==='issued'&&(!doc.expected_date||doc.expected_date>=today())&&canWrite(side+'_orders')&&<Link className="button primary" to={businessPath(business,side+'_orders/new')+'?quote='+doc.id}>Crear orden de {side==='sales'?'venta':'compra'}</Link>}
        {quote&&doc.status==='issued'&&(!doc.expected_date||doc.expected_date>=today())&&canWrite(side+'_invoices')&&<Link className="button secondary" to={businessPath(business,side+'_invoices/new')+'?quote='+doc.id}>Crear factura directa</Link>}
        {order&&canRead(stockResource)&&commercialLines.some(line=>line.inventory_item_id)&&<Link className="button secondary" to={businessPath(business,stockResource)+'?order_id='+doc.id}>{side==='sales'?'Ver entregas':'Ver recepciones'}</Link>}
        {order&&doc.status==='issued'&&canWrite(stockResource)&&commercialLines.some(line=>line.pending_fulfillment_quantity&&money(line.pending_fulfillment_quantity)!=='0')&&<Link className="button secondary" to={businessPath(business,stockResource+'/new')+'?order='+doc.id}>{side==='sales'?'Registrar entrega':'Registrar recepción'}</Link>}
        {order&&doc.status==='issued'&&doc.billing_status!=='billed' &&canWrite(side+'_invoices')&&<Link className="button primary" to={businessPath(business,side+'_invoices/new')+'?order='+doc.id}>Crear factura de {side==='sales'?'venta':'compra'}</Link>}
      </div>
    </section>}
    <article className="panel printable-document" style={{borderTopColor:presentation.data?.accent_color,borderTopWidth:3}}>
      <div className="document-paper-head"><div>{businessName&&<p className="document-issuer">{businessName}</p>}<p className="section-label">{presentation.data?.title??module.label}</p><p className="document-number">{doc.reference||'Borrador'}</p><p>{doc.description}</p></div><Status value={doc.status}/></div><DocumentHeader presentation={presentation.data}/><DocumentFieldDisplay data={custom.data?.header} top/>
      <dl className="document-meta"><div><dt>{config[resource].party}</dt><dd>{doc.party_name||'—'}</dd>{doc.party_tax_identifier&&<dd className="muted">{doc.party_tax_identifier}</dd>}{doc.billing_address&&<dd className="muted preserve-lines">{doc.billing_address}</dd>}</div>
        <div><dt>Fecha</dt><dd>{formatDate(doc.document_date||'—')}</dd></div><div><dt>Moneda</dt><dd>{doc.currency_code||'—'}</dd></div>
        {invoice&&<div><dt>Vencimiento</dt><dd>{formatDate(doc.due_date||'—')}</dd></div>}
        {invoice&&doc.physical_location_id&&<div><dt>{isSaleResource(resource)?'Entrega simultánea':'Recepción simultánea'}</dt><dd>{doc.physical_document_id&&canRead(isSaleResource(resource)?'delivery_notes':'goods_receipts')?<Link className="record-link" to={businessPath(business,(isSaleResource(resource)?'delivery_notes':'goods_receipts')+'/'+doc.physical_document_id)}>Ver movimiento físico</Link>:doc.status==='draft'?'Se registrará al contabilizar':'Movimiento vinculado'}</dd></div>}
        {note&&doc.physical_location_id&&<div><dt>Devolución física</dt><dd>{canRead('inventory_locations')?<Link className="record-link" to={businessPath(business,'inventory_locations/'+doc.physical_location_id)+'?tab=movements'}>Ver movimientos del almacén</Link>:'Movimiento vinculado'}</dd></div>}
        {note&&<div><dt>Factura vinculada</dt><dd>{doc.invoice_id&&canRead(invoiceResource(resource))?<Link className="record-link" to={businessPath(business,invoiceResource(resource)+'/'+doc.invoice_id)}>{doc.invoice_reference||doc.invoice_id}</Link>:doc.invoice_reference||'Sin asignación'}</dd></div>}
        {preInvoice&&<div><dt>{quote?'Válida hasta':'Entrega prevista'}</dt><dd>{doc.expected_date||'—'}</dd></div>}
        {cash&&<div><dt>Origen</dt><dd>{doc.bank_account_name??(doc.advance_from_id?'Anticipo':'—')}</dd></div>}
      </dl>
      {!cash&&<><div className="table-scroll document-lines" role="region" aria-label="Líneas del documento" tabIndex={0}>
        <table role="table" aria-label="Líneas del documento">
          <thead><tr>
            <th scope="col">Descripción</th>
            <th scope="col" className="numeric">Cantidad</th><th scope="col" className="numeric">Precio</th>
            <th scope="col" className="numeric">Base</th><th scope="col" className="numeric">Impuesto</th>
            <th scope="col" className="numeric">Total</th>
            {order&&<><th scope="col" className="numeric">Por facturar</th><th scope="col" className="numeric">{side==='sales'?'Por entregar':'Por recibir'}</th></>}
          </tr></thead>
          <tbody>{commercialLines.map(line=><tr key={line.id}>
            <td><div>{line.description||'—'}</div><LineFieldDisplay data={custom.data} record={line.id}/>
              {line.item_code&&<span className="muted text-xs">{line.item_code}</span>}
              {line.project_id&&canRead('projects')&&<div><Link className="record-link" to={businessPath(business,'projects/'+line.project_id)}>Ver proyecto</Link></div>}
            </td>
            <td className="numeric" data-label="Cantidad">{formatAmount(line.quantity)}</td>
            <td className="numeric" data-label="Precio">{formatAmount(line.unit_price)}</td>
            <td className="numeric" data-label="Base">{formatAmount(line.subtotal)}</td>
            <td className="numeric" data-label="Impuesto">{formatAmount(line.tax_total)}</td>
            <td className="numeric" data-label="Total">{formatAmount(line.total)}</td>
            {order&&<>
              <td className="numeric" data-label="Por facturar">{formatAmount(line.remaining_quantity ?? '0')}</td>
              <td className="numeric" data-label={side==='sales'?'Por entregar':'Por recibir'}>{line.pending_fulfillment_quantity==null?'—':formatAmount(line.pending_fulfillment_quantity)}</td>
            </>}
          </tr>)}</tbody>
        </table>
      </div>
        <div className="document-totals"><div><span>Subtotal</span><strong>{formatAmount(doc.subtotal)}</strong></div><div><span>Impuestos</span><strong>{formatAmount(doc.tax_total)}</strong></div>{money(doc.withholding_total)!=='0'&&<div><span>Retención</span><strong>{formatAmount(doc.withholding_total)}</strong></div>}<div className="document-grand"><span>Total {doc.currency_code}</span><strong>{formatAmount(doc.total)}</strong></div></div></>}
      {cash&&<>
        {doc.allocations.length>0&&<><h3 className="document-table-title">Asignaciones a facturas</h3><div className="table-scroll" tabIndex={0} role="region" aria-label="Asignaciones a facturas"><table><thead><tr><th>Factura</th><th className="numeric">Importe factura</th><th className="numeric">Importe movimiento</th><th className="numeric">Importe base asignado</th></tr></thead>
          <tbody>{doc.allocations.map(a=><tr key={a.id}><td><Link to={businessPath(business,invoiceResource(resource)+'/'+a.invoice_id)}>{a.invoice_reference}</Link></td><td className="numeric">{money(a.invoice_amount)} {a.invoice_currency_code}</td><td className="numeric">{money(a.amount)} {doc.currency_code}</td><td className="numeric">{money(a.base_amount)}</td></tr>)}</tbody></table></div></>}
        {doc.lines.length>0&&<><h3 className="document-table-title">Líneas directas</h3><div className="table-scroll" role="region" aria-label="Líneas directas" tabIndex={0}><table><thead><tr><th>Concepto</th><th className="numeric">Importe</th></tr></thead><tbody>{doc.lines.map(l=><tr key={l.id}><td>{l.description||l.account_id}<LineFieldDisplay data={custom.data} record={l.id}/>{l.project_id&&canRead('projects')&&<div><Link className="record-link" to={businessPath(business,'projects/'+l.project_id)}>Ver proyecto</Link></div>}</td><td className="numeric">{money(l.amount)}</td></tr>)}</tbody></table></div></>}
        <div className="document-totals"><div><span>Anticipo</span><strong>{money(doc.advance_amount)}</strong></div><div><span>Anticipo disponible</span><strong>{money(doc.available_advance)}</strong></div><div className="document-grand"><span>Total {doc.currency_code}</span><strong>{money(doc.total)}</strong></div></div>
      </>}
      {'inventory_cost_base' in doc&&doc.inventory_cost_base!==null&&<div className="document-balance"><div><span>Costo de ventas (moneda base)</span><strong>{money(doc.inventory_cost_base)}</strong></div></div>}
      {note&&doc.inventory_value_delta_base!==null&&<div className="document-balance"><div><span>Variación del valor de inventario (base)</span><strong>{money(doc.inventory_value_delta_base)}</strong></div>{doc.inventory_return_posting_id&&canRead('ledger')&&<Link className="record-link" to={businessPath(business,'ledger/'+doc.inventory_return_posting_id)+'?tab=postings'}>Ver costo de devolución</Link>}</div>}
      {note&&doc.status!=='draft'&&<div className="document-balance"><div><span>Aplicado al emitir</span><strong>{money(doc.applied_amount)} {doc.currency_code}</strong></div><div><span>Saldo a favor disponible</span><strong>{money(doc.available_credit)} {doc.currency_code}</strong></div></div>}
      {invoice&&<div className="document-balance"><div><span>Asignado</span><strong>{formatAmount(doc.allocated)} {doc.currency_code}</strong></div>{Number(doc.late_fee_amount)>0&&<div><span>Recargos por mora</span><strong>{formatAmount(doc.late_fee_amount)} {doc.currency_code}</strong></div>}<div><span>Saldo pendiente</span><strong>{formatAmount(doc.outstanding)} {doc.currency_code}</strong></div><div><span>Estado de pago</span><Status value={doc.payment_status}/></div></div>}
      {order&&<div className="document-balance"><span>Estado de facturación</span><Status value={doc.billing_status}/></div>}
      <DocumentFieldDisplay data={custom.data?.header}/><DocumentFooter presentation={presentation.data}/>
    </article>
    {'landed_costs' in doc&&doc.landed_costs.length>0&&<section className="panel"><h2>Costos adicionales de adquisición</h2><div className="table-scroll" tabIndex={0} role="region" aria-label="Distribución de costos adicionales"><table><thead><tr><th>Producto</th><th>Concepto</th><th>Valor sin impuestos</th><th>Impuesto</th></tr></thead><tbody>{doc.landed_cost_allocations.map(cost=><tr key={cost.id}><td>{cost.inventory_item_name}</td><td>{cost.description}</td><td>{money(cost.subtotal)} {doc.currency_code}</td><td>{money(cost.tax_total)} {doc.currency_code}</td></tr>)}</tbody></table></div></section>}
    <DocumentCustomFields business={business} resource={resource} record={doc.id} writable={module.can_edit} data={custom.data}/>
    {presentation.data&&canWrite('document_templates')&&module.can_edit&&<PresentationEditor business={business} resource={resource} id={doc.id} presentation={presentation.data}/>}
    {canRead('emails')&&<DocumentEmailPanel business={business} resource={resource} id={doc.id} canSend={module.can_edit&&canWrite('emails')&&['posted','issued'].includes(doc.status)}/>}
    <div className="document-actions mt-5 no-print">
      {doc.status==='draft'&&module.can_edit&&<button className="button danger" disabled={busy} onClick={()=>void action('delete')}>Eliminar borrador</button>}
      {preInvoice&&doc.status==='issued'&&module.can_edit&&(order&&doc.billing_status!=='pending'?<p className="muted small">Revierte las facturas vinculadas para cancelar la orden.</p>:<button className="button secondary" disabled={busy} onClick={()=>void action('cancel')}>{quote?'Cancelar cotización':'Cancelar orden'}</button>)}
      {invoice&&doc.status==='posted'&&money(doc.outstanding)!=='0'&&canWrite(resource==='sales_invoices'?'receipts':'payments')&&<Link className="button primary" to={businessPath(business,(resource==='sales_invoices'?'receipts':'payments')+'/new')+'?invoice='+doc.id}>{resource==='sales_invoices'?'Registrar recibo':'Registrar pago'}</Link>}
      {invoice&&doc.status==='posted'&&canWrite(resource==='sales_invoices'?'credit_notes':'debit_notes')&&<Link className="button secondary" to={businessPath(business,(resource==='sales_invoices'?'credit_notes':'debit_notes')+'/new')+'?invoice='+doc.id}>{resource==='sales_invoices'?'Emitir nota de crédito':'Emitir nota de débito'}</Link>}
      {invoice&&canRead(resource==='sales_invoices'?'credit_notes':'debit_notes')&&<Link className="button secondary" to={businessPath(business,resource==='sales_invoices'?'credit_notes':'debit_notes')+'?invoice_id='+doc.id}>Ver notas vinculadas</Link>}
      {cash&&doc.status==='posted'&&money(doc.available_advance)!=='0'&&<Link className="button secondary" to={businessPath(business,resource+'/new')+'?advance='+doc.id}>Aplicar anticipo</Link>}
      {'inventory_cost_posting_id' in doc&&doc.inventory_cost_posting_id&&canRead('ledger')&&<Link className="button secondary" to={ledgerPath(business,doc.inventory_cost_posting_id)}>Ver costo de ventas</Link>}
      {!preInvoice&&doc.posting_id&&canRead('ledger')&&<Link className="button secondary" to={ledgerPath(business,doc.posting_id)}>Ver libro mayor</Link>}
      {!preInvoice&&doc.reversal_id&&canRead('ledger')&&<Link className="button secondary" to={ledgerPath(business,doc.reversal_id)}>Ver reverso contable</Link>}
    </div>
    {note&&<Suspense fallback={<Loading/>}><NoteCredit business={business} module={module} modules={modules??[]} note={doc}/></Suspense>}
    {invoice&&doc.status!=='draft'&&canRead(isSaleResource(resource)?'delivery_notes':'goods_receipts')&&<InvoiceStockLinks business={business} resource={isSaleResource(resource)?'delivery_notes':'goods_receipts'} invoiceId={doc.id}/>}
    <AttachmentPanel business={business} modules={modules} document={{resource, id:doc.id, canEdit:module.can_edit}}/>
    {reverse&&<DetailDialog title="Revertir documento" subtitle={doc.reference} onClose={()=>{setReverse(false);setError(undefined)}}><form onSubmit={e=>{e.preventDefault();void action('reverse')}}>
      {error!==undefined&&<ErrorMessage error={error}/>}<div className="form-grid"><TextField label="Fecha de reversión" type="date" value={effectiveDate} onChange={setEffectiveDate} required/><TextField label="Motivo" value={reason} onChange={setReason} required/></div>
      <div className="form-actions justify-end"><button className="button secondary" type="button" onClick={()=>{setReverse(false);setError(undefined)}}>Cancelar</button><button className="button primary" disabled={busy}>Confirmar reversión</button></div>
    </form></DetailDialog>}
  </>
}

export function TradeWorkspace({business,businessName,module,modules,record}:Context&{record?:string}) {
  const [params]=useSearchParams()
  const isNew=record==='new',cashModule=isCashResource(module.code)
  const detail=useQuery({queryKey:['business',business,module.code,'detail',record],enabled:!!record&&!isNew,
    queryFn:()=>api<TradeDocument>(businessApi(business,module.code+'/'+record+'/'))})
  const orderId=isNew&&isInvoiceResource(module.code)?params.get('order'):null
  const quoteId=isNew&&(isInvoiceResource(module.code)||isOrderResource(module.code))?params.get('quote'):null
  const invoiceId=isNew&&(cashModule||isNoteResource(module.code))?params.get('invoice'):null
  const advanceId=isNew&&cashModule?params.get('advance'):null
  const order=useQuery({queryKey:['business',business,orderResource(module.code),'detail',orderId],enabled:!!orderId,
    queryFn:()=>api<Order>(businessApi(business,orderResource(module.code)+'/'+orderId+'/'))})
  const quote=useQuery({queryKey:['business',business,quoteResource(module.code),'detail',quoteId],enabled:!!quoteId,
    queryFn:()=>api<Quote>(businessApi(business,quoteResource(module.code)+'/'+quoteId+'/'))})
  const invoice=useQuery({queryKey:['business',business,invoiceResource(module.code),'detail',invoiceId],enabled:!!invoiceId,
    queryFn:()=>api<Invoice>(businessApi(business,invoiceResource(module.code)+'/'+invoiceId+'/'))})
  const advance=useQuery({queryKey:['business',business,module.code,'detail',advanceId],enabled:!!advanceId,
    queryFn:()=>api<Cash>(businessApi(business,module.code+'/'+advanceId+'/'))})
  if(!record)return <TradeList business={business} module={module}/>
  if(isNew){
    if(!module.can_edit)return <Empty>Operación no disponible.</Empty>
    if((orderId&&order.isPending)||(quoteId&&quote.isPending)||(invoiceId&&invoice.isPending)||(advanceId&&advance.isPending))return <Loading/>
    if(order.isError||quote.isError||invoice.isError||advance.isError)return <ErrorMessage error={order.error??quote.error??invoice.error??advance.error}/>
    return cashModule?<CashForm business={business} module={module} modules={modules} prefill={invoice.data??undefined} advancePrefill={advance.data??undefined}/>:
      <CommercialForm modules={modules} key={module.code+':'+(orderId??'')+':'+(quoteId??'')} business={business} module={module} prefill={order.data??undefined} quotePrefill={quote.data??undefined} notePrefill={isNoteResource(module.code)?invoice.data??undefined:undefined}/>
  }
  if(detail.isPending)return <Loading/>
  if(detail.isError)return <ErrorMessage error={detail.error}/>
  const doc=detail.data
  if(params.get('edit')==='1'&&doc.status==='draft'&&module.can_edit)return isCash(doc)?
    <CashForm business={business} module={module} modules={modules} doc={doc}/>:<CommercialForm business={business} module={module} modules={modules} doc={doc}/>
  return <TradeDetail business={business} businessName={businessName} module={module} modules={modules} doc={doc}/>
}
