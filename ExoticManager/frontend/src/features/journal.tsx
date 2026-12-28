import { ChevronLeft, Plus, TrashBin } from '@gravity-ui/icons'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { lazy, Suspense, useState, type FormEvent } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { api, businessApi, businessPath, type Module, type Page } from '../shared/api'
import type { components } from '../shared/generated'
import { DetailDialog, Empty, ErrorMessage, Loading, Pager } from '../shared/ui'
import { DocumentCustomFields, DocumentFieldDisplay, useCustomDocumentValues } from './custom-fields'
import { DocumentHeader, DocumentFooter, DocumentPDFLink, DocumentEmailPanel, PresentationEditor, usePresentation } from './document-preferences'
import { display, RelationControl } from './catalogs'
import { initializeStock, openingStockPayload, type InitialStock } from './opening-inventory-state'
const OpeningInventoryEditor = lazy(() => import('./opening-inventory').then(module => ({default:module.OpeningInventoryEditor})))

type Journal = components['schemas']['Journal']
type Opening = components['schemas']['Opening']
type Posting = components['schemas']['Posting']
type Line = { line_id?:string;account_id:string; currency_id:string; debit:string; credit:string; division_id:string|null; project_id:string|null; description:string }
type Document = Journal | Opening
const blankLine = ():Line=>({account_id:'',currency_id:'',debit:'0',credit:'0',division_id:null,project_id:null,description:''})
function localDate():string {
  const now=new Date()
  return [now.getFullYear(),String(now.getMonth()+1).padStart(2,'0'),String(now.getDate()).padStart(2,'0')].join('-')
}

function scaled(value:string):bigint|null{
  if(!/^\d+(\.\d{0,8})?$/.test(value))return null
  const [whole,fraction='']=value.split('.')
  return BigInt(whole)*100000000n+BigInt((fraction+'00000000').slice(0,8))
}
function amount(value:bigint):string {
  const whole=value/100000000n
  const fraction=String(value%100000000n).padStart(8,'0').replace(/0+$/,'')
  return fraction?`${whole}.${fraction}`:String(whole)
}

export function JournalScreen({business,module,modules,record}:{business:string;module:Module;modules:Module[];record?:string}){
  const opening=module.code==='opening_balances'
  const [page,setPage]=useState(1)
  const query=useQuery({queryKey:['business',business,module.code,'list',page],enabled:!record,
    queryFn:()=>api<Page<Document>>(businessApi(business,`${module.code}/?page=${page}`))})
  const detail=useQuery({queryKey:['business',business,module.code,'detail',record],enabled:!!record&&record!=='new',
    queryFn:()=>api<Document>(businessApi(business,`${module.code}/${record}/`))})
  const editable=module.can_edit&&(!opening||module.can_administer)
  const back=businessPath(business,module.code)
  if(record==='new')return editable?<JournalForm business={business} module={module} modules={modules}/>:<Empty>Operación no disponible.</Empty>
  if(record){
    if(detail.isPending)return <Loading/>
    if(detail.isError)return <ErrorMessage error={detail.error}/>
    return <JournalForm key={detail.data.id} business={business} module={module} modules={modules} document={detail.data}/>
  }
  return <><div className="page-heading"><div><p className="section-label">{module.group}</p><h1>{module.label}</h1><p className="muted">{opening?'Registra los saldos de apertura una sola vez.':'Prepara borradores, contabiliza y revierte movimientos.'}</p></div>
    {editable&&(!opening||query.data?.count===0)&&<Link className="button primary" to={back+'/new'}><Plus/>{opening?'Registrar saldo inicial':'Nuevo asiento'}</Link>}</div>
    <div className="panel">{query.isPending?<Loading/>:query.isError?<ErrorMessage error={query.error}/>:<>
      <div className="table-scroll" tabIndex={0} role="region" aria-label={module.label}><table><thead><tr><th>Referencia</th><th>Fecha</th><th>Descripción</th><th>Estado</th><th>Partidas</th><th>Acción</th></tr></thead>
        <tbody>{query.data.results.map(d=><tr key={d.id}><td className="mono">{d.reference||'Borrador'}</td><td>{'entry_date'in d?d.entry_date:d.effective_date}</td>
          <td><Link className="record-link" to={back+'/'+d.id}>{d.description||d.reference||'Asiento'}</Link></td><td><span className="status-tag">{'status'in d?display(d.status):d.reversal_id?'Revertido':'Contabilizado'}</span></td><td>{d.lines.length}</td><td><Link className="icon-button" aria-label={`Abrir ${d.description||d.id}`} to={back+'/'+d.id}><ChevronLeft className="rotate-180"/></Link></td></tr>)}</tbody>
      </table></div>{!query.data.results.length&&<Empty>Todavía no hay registros.</Empty>}<Pager data={query.data} page={page} setPage={setPage}/>
    </>}</div></>
}

function JournalForm({business,module,modules,document}:{business:string;module:Module;modules:Module[];document?:Document}){
  const opening=module.code==='opening_balances'
  const presentation=usePresentation(business,module.code,document?.id??'')
  const custom=useCustomDocumentValues(business,module.code,document?.id??'')
  const showProject=!opening&&modules.some(item=>item.code==='projects')
  const [date,setDate]=useState(document?('entry_date'in document?document.entry_date:document.effective_date):localDate())
  const [description,setDescription]=useState(document?.description??'')
  const [lines,setLines]=useState<Line[]>(()=>document?document.lines.map(l=>({
    ...(!opening?{line_id:l.id}:{}),account_id:l.account_id,currency_id:l.currency_id,debit:l.debit,credit:l.credit,division_id:l.division_id??null,project_id:'project_id' in l?l.project_id??null:null,description:l.description??'',
  })):[blankLine(),blankLine()])
  const [inventory,setInventory]=useState<InitialStock[]>(()=>document&&'inventory' in document?initializeStock(document.inventory):[])
  const [version]=useState(document?.version)
  const [busy,setBusy]=useState(false)
  const [dirty,setDirty]=useState(false)
  const [error,setError]=useState<unknown>()
  const [reverseDate,setReverseDate]=useState(localDate())
  const [reason,setReason]=useState('')
  const [showReverse,setShowReverse]=useState(false)
  const client=useQueryClient()
  const navigate=useNavigate()
  const back=businessPath(business,module.code)
  const isDraft=!!document&&'status'in document&&document.status==='draft'
  const posted=!!document&&!isDraft
  const canEdit=module.can_edit&&(!opening||module.can_administer)&&!posted
  const reversible=module.can_edit&&(!opening||module.can_administer)&&posted&&!document?.reversal_id&&!(document&&'stock_reversal_date' in document&&document.stock_reversal_date)
  const basePosting=useQuery({queryKey:['business',business,'posting',document?.posting_id],enabled:!!document?.posting_id,
    queryFn:()=>api<Posting>(businessApi(business,`ledger/postings/${document!.posting_id}/`))})
  const currencyOptions=useQuery({queryKey:['business',business,'currencies','journal-options'],
    queryFn:()=>api<Page<components['schemas']['BusinessCurrency']>>(businessApi(business,'currencies/?page_size=100'))})
  const totals = new Map<string,{d:bigint;c:bigint}>()
  for(const line of lines){
    const d=scaled(line.debit),c=scaled(line.credit)
    if(!line.currency_id||d===null||c===null)continue
    const group=totals.get(line.currency_id)??{d:0n,c:0n}
    group.d+=d;group.c+=c;totals.set(line.currency_id,group)
  }
  function editLine(index:number,field:keyof Line,value:string|null){
    setLines(old=>old.map((row,i)=>i===index?{...row,[field]:value}:row));setDirty(true)
  }
  async function execute(method:string,action='',data?:unknown){
    setBusy(true);setError(undefined)
    try{
      await api(businessApi(business,`${module.code}/${document?document.id+'/':''}${action}`),{
        method,headers:document?{'If-Match':`"${version}"`}:{},body:data===undefined?undefined:JSON.stringify(data),
      })
      await client.invalidateQueries({queryKey:['business',business]});navigate(back)
    }catch(e){setError(e)}finally{setBusy(false)}
  }
  function save(e:FormEvent){
    e.preventDefault()
    if(opening&&!window.confirm('¿Contabilizar los saldos iniciales?'))return
    void execute(document?'PATCH':'POST','',{[opening?'effective_date':'entry_date']:date,description,lines:opening?lines.map(({project_id,line_id,...line})=>line):lines,...(opening?{inventory:openingStockPayload(inventory)}:{})})
  }
  return <><Link className="back-link" to={back}><ChevronLeft/> {module.label}</Link>
    <div className="page-heading"><div><h1>{document?.reference|| (opening?'Saldo inicial':'Asiento contable')}</h1><p className="muted">{posted?'Movimiento confirmado': 'Las partidas se validan al contabilizar.'}</p></div>
      <div className="document-actions">{!opening&&document&&<DocumentPDFLink business={business} resource={module.code} id={document.id}/>}
      {posted&&document?.posting_id&&<Link className="button secondary" to={businessPath(business,'ledger/'+document.posting_id)+'?tab=postings'}>Ver libro mayor</Link>}</div></div>
    <form className="panel journal-panel" onSubmit={save}><DocumentHeader presentation={presentation.data}/><DocumentFieldDisplay data={custom.data?.header} top/>{!showReverse&&error!==undefined&&<ErrorMessage error={error}/>}
      <fieldset disabled={busy}><div className="form-grid mb-6">
        <label className="field"><span>Fecha contable</span><input type="date" disabled={!canEdit} required value={date} onChange={e=>{setDate(e.target.value);setDirty(true)}}/></label>
        <label className="field"><span>Descripción</span><input disabled={!canEdit} value={description} maxLength={255} onChange={e=>{setDescription(e.target.value);setDirty(true)}}/></label></div>
        {opening&&(inventory.length>0||modules.some(m=>m.code==='inventory_items')&&modules.some(m=>m.code==='inventory_locations'))&&<Suspense fallback={<Loading/>}><OpeningInventoryEditor business={business} items={inventory} editable={canEdit} onChange={values=>{setInventory(values);setDirty(true)}}/></Suspense>}
        <div className="table-scroll" tabIndex={0} role="region" aria-label="Partidas contables"><table className="entry-lines"><thead><tr><th>Cuenta</th><th>Moneda</th><th>Débito</th><th>Crédito</th><th>División</th>{showProject&&<th>Proyecto</th>}<th>Concepto</th>{canEdit&&<th><span className="sr-only">Acción</span></th>}</tr></thead>
          <tbody>{lines.map((line,index)=><tr key={index}>
            <td><RelationControl business={business} endpoint="ledger/accounts" label={`Cuenta ${index+1}`} value={line.account_id} onChange={v=>editLine(index,'account_id',v)} required disabled={!canEdit}/></td>
            <td><RelationControl business={business} endpoint="currencies" label={`Moneda ${index+1}`} value={line.currency_id} onChange={v=>editLine(index,'currency_id',v)} required disabled={!canEdit}/></td>
            <td><input disabled={!canEdit} aria-label={`Débito ${index+1}`} inputMode="decimal" required value={line.debit} onChange={e=>editLine(index,'debit',e.target.value)}/></td>
            <td><input disabled={!canEdit} aria-label={`Crédito ${index+1}`} inputMode="decimal" required value={line.credit} onChange={e=>editLine(index,'credit',e.target.value)}/></td>
            <td><RelationControl business={business} endpoint="divisions" label={`División ${index+1}`} value={line.division_id??''} onChange={v=>editLine(index,'division_id',v||null)} disabled={!canEdit}/></td>
            {showProject&&<td><RelationControl business={business} endpoint="projects" label={`Proyecto ${index+1}`} value={line.project_id??''} onChange={v=>editLine(index,'project_id',v||null)} disabled={!canEdit} filter={row=>row.is_active!==false}/></td>}
            <td><input disabled={!canEdit} aria-label={`Concepto ${index+1}`} value={line.description} onChange={e=>editLine(index,'description',e.target.value)} maxLength={255}/></td>
            {canEdit&&<td><button className="icon-button" aria-label={`Eliminar partida ${index+1}`} type="button" onClick={()=>{setLines(old=>old.filter((_,i)=>i!==index));setDirty(true)}}><TrashBin/></button></td>}
          </tr>)}</tbody></table></div>
        {canEdit&&lines.length<200&&<button type="button" className="button secondary mt-4" onClick={()=>{setLines(old=>[...old,blankLine()]);setDirty(true)}}><Plus/> Agregar partida</button>}
      </fieldset>
      <div className="totals-strip">{[...totals.entries()].map(([id,total])=><div key={id}><span className="muted">{currencyOptions.data?.results.find(c=>c.id===id)?.currency_code??'Moneda'}</span><strong>Débito {amount(total.d)}</strong><strong>Crédito {amount(total.c)}</strong></div>)}
        {basePosting.data&&<div><span className="muted">{basePosting.data.base_currency_code} contabilizado</span><strong>Débito {basePosting.data.debit_total}</strong><strong>Crédito {basePosting.data.credit_total}</strong></div>}</div>
      {canEdit&&<div className="form-actions">{isDraft&&<button type="button" className="button danger" disabled={busy} onClick={()=>{if(window.confirm('¿Eliminar borrador?'))void execute('DELETE')}}><TrashBin/> Eliminar borrador</button>}
        <div className="flex gap-2 ml-auto"><button className="button secondary" disabled={busy}>{opening?'Contabilizar saldo inicial':'Guardar borrador'}</button>
          {isDraft&&<button className="button primary" type="button" disabled={busy||dirty} onClick={()=>{if(window.confirm('¿Confirmar el asiento en el libro mayor?'))void execute('POST','post/',{})}}>Contabilizar</button>}</div></div>}
      {reversible&&<div className="form-actions"><button type="button" className="button secondary" aria-haspopup="dialog" onClick={()=>{setError(undefined);setShowReverse(true)}}>Revertir movimiento</button></div>}
      <DocumentFieldDisplay data={custom.data?.header}/><DocumentFooter presentation={presentation.data}/>
    </form>
    {!opening&&document&&<DocumentCustomFields business={business} resource={module.code} record={document.id} writable={module.can_edit} data={custom.data}/>}
    {!opening&&document&&presentation.data&&module.can_edit&&modules.some(item=>item.code==='document_templates'&&item.can_edit)&&<PresentationEditor business={business} resource={module.code} id={document.id} presentation={presentation.data}/>}
    {!opening&&document&&modules.some(item=>item.code==='emails')&&<DocumentEmailPanel business={business} resource={module.code} id={document.id} canSend={posted&&module.can_edit&&modules.some(item=>item.code==='emails'&&item.can_edit)}/>}
    {showReverse&&reversible&&<DetailDialog title="Reversión" subtitle={document?.reference} onClose={()=>{setError(undefined);setShowReverse(false)}}><form onSubmit={e=>{e.preventDefault();if(window.confirm('¿Registrar un asiento de reversión?'))void execute('POST','reverse/',{effective_date:reverseDate,reason})}}>
      {error!==undefined&&<ErrorMessage error={error}/>}<div className="form-grid"><label className="field"><span>Fecha de reversión</span><input type="date" required value={reverseDate} onChange={e=>setReverseDate(e.target.value)}/></label><label className="field"><span>Motivo</span><input required value={reason} onChange={e=>setReason(e.target.value)}/></label></div><button className="button primary mt-4" disabled={busy}>Confirmar reversión</button></form></DetailDialog>}
    {document?.reversal_id&&<Link className="button secondary mt-4" to={businessPath(business,'ledger/'+document.reversal_id)+'?tab=postings'}>Ver reverso en libro mayor</Link>}
  </>
}
