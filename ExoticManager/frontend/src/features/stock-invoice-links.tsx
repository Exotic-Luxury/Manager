import { useState, type FormEvent } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { api, businessApi, businessPath, type Page } from '../shared/api'
import { Empty, ErrorMessage, Loading } from '../shared/ui'
import { RelationControl } from './catalogs'

type StockResource='goods_receipts'|'delivery_notes'
type StockLink={id:string;version:number;document_id:string;document_reference:string;document_status:string;invoice_id:string;invoice_reference:string;invoice_status:string;is_active:boolean}
const invoiceResource=(resource:StockResource)=>resource==='goods_receipts'?'purchase_invoices':'sales_invoices'
const active=(link:StockLink)=>link.is_active&&link.document_status==='posted'&&link.invoice_status==='posted'

function useLinks(business:string,resource:StockResource,field:'document_id'|'invoice_id',id:string){
  return useQuery({queryKey:['business',business,resource,'invoice_links',field,id],queryFn:()=>api<Page<StockLink>>(businessApi(business,`${resource}/invoice_links/?${field}=${id}&page_size=100`))})
}
export function StockInvoiceLinks({business,resource,document,canEdit}:{business:string;resource:StockResource;document:{id:string;party_id:string;status:string};canEdit:boolean}){
  const query=useLinks(business,resource,'document_id',document.id),client=useQueryClient()
  const [invoice,setInvoice]=useState(''),[error,setError]=useState<unknown>(),[busy,setBusy]=useState(false)
  const endpoint=resource+'/invoice_links/',invoiceEndpoint=invoiceResource(resource)
  async function link(event:FormEvent){
    event.preventDefault();setBusy(true);setError(undefined)
    try{await api(businessApi(business,endpoint),{method:'POST',body:JSON.stringify({document_id:document.id,invoice_id:invoice})});setInvoice('');await client.invalidateQueries({queryKey:['business',business]})}catch(e){setError(e)}finally{setBusy(false)}
  }
  async function unlink(row:StockLink){
    if(!window.confirm('¿Desvincular esta factura del movimiento físico?'))return
    setBusy(true);setError(undefined)
    try{await api(businessApi(business,endpoint+row.id+'/'),{method:'PATCH',headers:{'If-Match':`"${row.version}"`},body:JSON.stringify({is_active:false})});await client.invalidateQueries({queryKey:['business',business]})}catch(e){setError(e)}finally{setBusy(false)}
  }
  return <section className="panel"><h2>Factura vinculada</h2>{error!==undefined&&<ErrorMessage error={error}/>}
    {query.isPending?<Loading/>:query.isError?<ErrorMessage error={query.error}/>:<>{query.data.results.length===0?<Empty>No se ha vinculado una factura.</Empty>:<ul className="form-panel">{query.data.results.map(row=><li key={row.id} className="flex flex-wrap items-center gap-3"><Link className="record-link" to={businessPath(business,invoiceEndpoint+'/'+row.invoice_id)}>{row.invoice_reference}</Link><span className="status-tag">{active(row)?'Vigente':'Histórico'}</span>{canEdit&&row.is_active&&<button className="button secondary" disabled={busy} onClick={()=>void unlink(row)}>Desvincular</button>}</li>)}</ul>}
    {canEdit&&document.status==='posted'&&!query.data.results.some(row=>row.is_active)&&<form className="form-panel" onSubmit={link}><RelationControl business={business} endpoint={invoiceEndpoint} label="Factura contabilizada" value={invoice} required onChange={setInvoice} filter={row=>row.status==='posted'&&row.party_id===document.party_id} labelFor={row=>String(row.reference??'')}/><button className="button secondary" disabled={!invoice||busy}>Vincular factura</button></form>}</>}
  </section>
}

export function InvoiceStockLinks({business,resource,invoiceId}:{business:string;resource:StockResource;invoiceId:string}){
  const query=useLinks(business,resource,'invoice_id',invoiceId)
  if(query.isPending)return <Loading/>
  if(query.isError)return <ErrorMessage error={query.error}/>
  if(!query.data.results.length)return null
  return <section className="panel"><h2>Movimientos físicos vinculados</h2><ul className="form-panel">{query.data.results.map(row=><li key={row.id}><Link className="record-link" to={businessPath(business,resource+'/'+row.document_id)}>{row.document_reference}</Link> <span className="status-tag">{active(row)?'Vigente':'Histórico'}</span></li>)}</ul></section>
}
