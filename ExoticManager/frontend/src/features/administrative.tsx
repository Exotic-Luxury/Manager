import { ArrowDownToLine, ChevronLeft, Plus, TrashBin } from '@gravity-ui/icons'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { api, businessApi, businessPath, formatDecimal, type Module, type Page } from '../shared/api'
import { Empty, ErrorMessage, Loading, Pager } from '../shared/ui'
import { AttachmentPanel } from './attachments'
import { CatalogPanel, RelationControl, Tabs, type Catalog, type Field } from './catalogs'

type Context = {business:string;module:Module;modules:Module[];record?:string}
const field=(name:string,label:string,extra:Partial<Field>={}):Field=>({name,label,...extra})
const text=(name:string,label:string,required=false)=>field(name,label,{required})
const relation=(name:string,label:string,endpoint:string,required=true)=>field(name,label,{kind:'relation',endpoint,required})
const check=(name:string,label:string)=>field(name,label,{kind:'checkbox',initial:true})
const today=()=>new Date().toLocaleDateString('sv-SE',{timeZone:'America/Bogota'})
const folderTargets=['customers','suppliers','projects','sales_quotes','sales_orders','sales_invoices','purchase_quotes','purchase_orders','purchase_invoices','credit_notes','debit_notes','payments','receipts','journal_entries','inventory_items','employees','fixed_assets','intangible_assets']
const recurringTargets=['sales_quotes','sales_orders','sales_invoices','purchase_quotes','purchase_orders','purchase_invoices','receipts','payments','journal_entries','inter_account_transfers','payslips']
const options=(modules:Module[],targets:string[])=>modules.filter(m=>targets.includes(m.code)).map(m=>({value:m.code,label:m.label}))
const create=(business:string,endpoint:string,data:unknown)=>api(businessApi(business,endpoint+'/'),{method:'POST',body:JSON.stringify(data)})
const mutate=(business:string,endpoint:string,version:number,data?:unknown,method='POST')=>api(businessApi(business,endpoint+'/'),{method,headers:{'If-Match':`"${version}"`},...(data===undefined?{}:{body:JSON.stringify(data)})})

const folderSpec:Catalog={endpoint:'folders',singular:'carpeta',columns:[{name:'name',label:'Nombre'},{name:'description',label:'Descripción'}],fields:[text('name','Nombre',true),field('description','Descripción',{kind:'textarea'})]}
function FolderWorkspace(props:Context){
 const {business,module,modules,record}=props
 const members:Catalog={endpoint:'folders/memberships',singular:'vínculo',columns:[{name:'object_name',label:'Registro'},{name:'resource',label:'Módulo'}],fields:[relation('folder_id','Carpeta','folders'),field('resource','Módulo',{kind:'select',choices:options(modules,folderTargets),required:true}),field('object_id','Registro',{kind:'relation',endpointFrom:'resource',required:true})]}
 return <Tabs business={business} module={module} record={record} tabs={[
  {key:'folders',label:'Carpetas',render:tab=><><CatalogPanel business={business} module={module} record={record} tab={tab} spec={folderSpec}/>{record&&record!=='new'&&<><FolderContents {...props} record={record}/><AttachmentPanel business={business} modules={modules} document={{resource:'folders',id:record,canEdit:module.can_edit}}/></>}</>},
  {key:'memberships',label:'Vínculos',render:tab=><CatalogPanel business={business} module={module} record={record} tab={tab} spec={members}/>}
 ]}/>
}
type Membership={id:string;version:number;resource:string;object_id:string;object_name:string}
function FolderContents({business,module,modules,record}:Context&{record:string}){
 const client=useQueryClient(),[error,setError]=useState<unknown>(),[page,setPage]=useState(1)
 const rows=useQuery({queryKey:['business',business,'folder_members',record,page],queryFn:()=>api<Page<Membership>>(businessApi(business,`folders/memberships/?folder_id=${record}&page=${page}`))})
 async function remove(row:Membership){if(!confirm('¿Quitar este vínculo de la carpeta?'))return;try{await mutate(business,'folders/memberships/'+row.id,row.version,undefined,'DELETE');await client.invalidateQueries({queryKey:['business',business]})}catch(e){setError(e)}}
 return <section className="panel administrative-panel"><div className="page-heading"><h2>Registros vinculados</h2>{module.can_edit&&<Link className="button secondary" to={businessPath(business,'folders/new')+'?tab=memberships'}><Plus/> Vincular registro</Link>}</div>{error!==undefined&&<ErrorMessage error={error}/>}
 {rows.isPending?<Loading/>:rows.isError?<ErrorMessage error={rows.error}/>:<>{rows.data.results.length===0?<Empty>Esta carpeta no contiene registros vinculados.</Empty>:<div className="table-scroll" tabIndex={0} role="region" aria-label="Registros vinculados"><table><thead><tr><th>Registro</th><th>Módulo</th><th>Acciones</th></tr></thead><tbody>{rows.data.results.map(row=><tr key={row.id}><td><Link className="record-link" to={businessPath(business,row.resource+'/'+row.object_id)}>{row.object_name}</Link></td><td>{modules.find(m=>m.code===row.resource)?.label??row.resource}</td><td>{module.can_edit&&<button className="icon-button" title="Quitar vínculo" aria-label={'Quitar '+row.object_name} onClick={()=>void remove(row)}><TrashBin/></button>}</td></tr>)}</tbody></table></div>}<Pager data={rows.data} page={page} setPage={setPage}/></>}
 </section>
}

const recurringSpec=(modules:Module[]):Catalog=>({endpoint:'recurring_transactions',singular:'serie recurrente',columns:[{name:'name',label:'Serie'},{name:'template_name',label:'Plantilla'},{name:'next_date',label:'Próxima fecha'},{name:'frequency',label:'Frecuencia'},{name:'is_active',label:'Estado'},{name:'last_error',label:'Último error'}],fields:[text('name','Nombre',true),field('resource','Documento base',{kind:'select',choices:options(modules.filter(m=>m.can_edit),recurringTargets),required:true}),field('template_id','Plantilla',{kind:'relation',endpointFrom:'resource',required:true}),field('frequency','Frecuencia',{kind:'select',initial:'monthly',required:true,choices:[{value:'daily',label:'Diaria'},{value:'weekly',label:'Semanal'},{value:'monthly',label:'Mensual'},{value:'yearly',label:'Anual'}]}),field('interval','Cada',{kind:'integer',initial:'1',required:true}),field('next_date','Próxima fecha',{kind:'date',initial:today(),required:true}),field('end_date','Fecha final',{kind:'date'}),check('is_active','Activa')]})
type Occurrence={id:string;scheduled_date:string;resource:string;document_id:string}
function RecurringWorkspace(props:Context){
 const {business,module,modules,record}=props
 return <><CatalogPanel business={business} module={module} record={record} spec={recurringSpec(modules)}/>{record&&record!=='new'&&<OccurrencePanel {...props} record={record}/>}</>
}
function OccurrencePanel({business,module,modules,record}:Context&{record:string}){
 const client=useQueryClient(),[error,setError]=useState<unknown>(),[busy,setBusy]=useState(false)
 const query=useQuery({queryKey:['business',business,'recurring_occurrences',record],queryFn:()=>api<Occurrence[]>(businessApi(business,'recurring_transactions/'+record+'/occurrences/'))})
 async function generate(){setBusy(true);setError(undefined);try{await create(business,'recurring_transactions/'+record+'/generate',{});await client.invalidateQueries({queryKey:['business',business]})}catch(e){setError(e)}finally{setBusy(false)}}
 return <section className="panel administrative-panel"><div className="page-heading"><h2>Documentos generados</h2>{module.can_edit&&<button className="button secondary" disabled={busy} onClick={()=>void generate()}>Generar pendiente</button>}</div>{error!==undefined&&<ErrorMessage error={error}/>}
 {query.isPending?<Loading/>:query.isError?<ErrorMessage error={query.error}/>:query.data.length===0?<Empty>La serie todavía no ha generado documentos.</Empty>:<div className="table-scroll" tabIndex={0} role="region" aria-label="Documentos generados"><table><thead><tr><th>Fecha programada</th><th>Documento</th></tr></thead><tbody>{query.data.map(row=><tr key={row.id}><td>{row.scheduled_date}</td><td><Link className="record-link" to={businessPath(business,row.resource+'/'+row.document_id)}>{modules.find(m=>m.code===row.resource)?.label??row.resource} · Abrir borrador</Link></td></tr>)}</tbody></table></div>}
 </section>
}

const extensionSpec:Catalog={endpoint:'extensions',singular:'extensión',exact:'code',columns:[{name:'code',label:'Código'},{name:'name',label:'Nombre'},{name:'url',label:'URL'},{name:'is_active',label:'Estado'}],fields:[text('code','Código',true),text('name','Nombre',true),field('description','Descripción',{kind:'textarea'}),text('url','URL HTTPS'),field('is_active','Habilitada',{kind:'checkbox',initial:false})]}
const configSpec:Catalog={endpoint:'extensions/configurations',singular:'configuración',columns:[{name:'extension_id',label:'Extensión'}],fields:[relation('extension_id','Extensión','extensions'),field('manifest','Configuración JSON (snake_case)',{kind:'json',initial:'{}'})]}
function ExtensionLink({business,id}:{business:string;id:string}){
 const query=useQuery({queryKey:['business',business,'extensions','detail',id],queryFn:()=>api<{url:string;is_active:boolean;name:string}>(businessApi(business,'extensions/'+id+'/'))})
 return query.data?.is_active&&query.data.url?<section className="panel administrative-panel"><h2>{query.data.name}</h2><a className="button secondary" href={query.data.url} target="_blank" rel="noopener noreferrer">Abrir extensión</a></section>:null
}
function ExtensionsWorkspace(props:Context){const {business,module,record}=props;return <Tabs business={business} module={module} record={record} tabs={[
 {key:'extensions',label:'Extensiones',render:tab=><><CatalogPanel business={business} module={module} record={record} tab={tab} spec={extensionSpec}/>{record&&record!=='new'&&<ExtensionLink business={business} id={record}/>}</>},
 {key:'configuration',label:'Configuraciones',render:tab=><CatalogPanel business={business} module={module} record={record} tab={tab} spec={configSpec}/>}
]}/>}

const portalSpec:Catalog={endpoint:'customer_portals',singular:'portal de cliente',columns:[{name:'customer_name',label:'Cliente'},{name:'is_active',label:'Estado'}],fields:[{...relation('customer_id','Cliente','customers'),immutable:true},check('is_active','Activo'),check('show_quotes','Mostrar cotizaciones'),check('show_orders','Mostrar órdenes'),check('show_invoices','Mostrar facturas'),check('show_receipts','Mostrar recibos'),check('show_credit_notes','Mostrar notas de crédito'),check('show_delivery_notes','Mostrar entregas')]}
type Grant={id:string;version:number;customer_name:string;label:string;expires_at:string;revoked_at:string|null;last_used_at:string|null;portal_id:string}
function PortalWorkspace({business,module,record}:Context){return <Tabs business={business} module={module} record={record} tabs={[
 {key:'portals',label:'Portales',render:tab=><CatalogPanel business={business} module={module} record={record} tab={tab} spec={portalSpec}/>},
 {key:'grants',label:'Accesos de clientes',render:()=> <PortalGrants business={business} module={module}/>}
]}/>}
function PortalGrants({business,module}:{business:string;module:Module}){
 const client=useQueryClient(),[portal,setPortal]=useState(''),[label,setLabel]=useState(''),[expires,setExpires]=useState(''),[url,setUrl]=useState(''),[copied,setCopied]=useState(false),[error,setError]=useState<unknown>(),[busy,setBusy]=useState(false),[page,setPage]=useState(1)
 const grants=useQuery({queryKey:['business',business,'portal_grants',page],queryFn:()=>api<Page<Grant>>(businessApi(business,'customer_portals/grants/?page='+page))})
 async function issue(e:FormEvent){e.preventDefault();setError(undefined);setBusy(true);try{const grant=await api<Grant&{access_url:string}>(businessApi(business,'customer_portals/grants/'),{method:'POST',body:JSON.stringify({portal_id:portal,label,expires_at:new Date(expires).toISOString()})});setUrl(new URL(grant.access_url,window.location.origin).href);setCopied(false);setLabel('');await client.invalidateQueries({queryKey:['business',business,'portal_grants']})}catch(e){setError(e)}finally{setBusy(false)}}
 async function revoke(grant:Grant){if(!confirm('¿Revocar este acceso?'))return;try{await mutate(business,'customer_portals/grants/'+grant.id+'/revoke',grant.version,{});await client.invalidateQueries({queryKey:['business',business,'portal_grants']})}catch(e){setError(e)}}
 return <><section className="panel administrative-panel"><h2>Emitir acceso</h2>{error!==undefined&&<ErrorMessage error={error}/>}
 {module.can_edit&&<form className="administrative-form" onSubmit={issue}><div className="form-grid"><RelationControl business={business} endpoint="customer_portals" label="Portal" value={portal} onChange={setPortal} required filter={r=>r.is_active===true} labelFor={r=>String(r.customer_name??r.id)}/><label className="field"><span>Etiqueta</span><input required value={label} maxLength={100} onChange={e=>setLabel(e.target.value)}/></label><label className="field"><span>Vencimiento</span><input type="datetime-local" required value={expires} onChange={e=>setExpires(e.target.value)}/></label></div><button className="button primary" disabled={busy}>Generar enlace</button></form>}
 {url&&<div className="administrative-form" role="status"><p>Enlace disponible en esta sesión. Cópialo para entregarlo al cliente.</p><label className="field"><span>Enlace privado</span><input readOnly value={url}/></label><button className="button secondary" onClick={async()=>{try{await navigator.clipboard.writeText(url);setCopied(true)}catch(failure){setError(failure)}}}>{copied?'Enlace copiado':'Copiar enlace'}</button></div>}</section>
 <section className="panel administrative-panel"><h2>Accesos emitidos</h2>{grants.isPending?<Loading/>:grants.isError?<ErrorMessage error={grants.error}/>:<>{grants.data.results.length===0?<Empty>No hay accesos emitidos.</Empty>:<div className="table-scroll" tabIndex={0} role="region" aria-label="Accesos emitidos"><table><thead><tr><th>Cliente</th><th>Etiqueta</th><th>Vencimiento</th><th>Estado</th><th>Acción</th></tr></thead><tbody>{grants.data.results.map(g=><tr key={g.id}><td>{g.customer_name}</td><td>{g.label}</td><td>{new Date(g.expires_at).toLocaleString('es-CO')}</td><td>{g.revoked_at?'Revocado':new Date(g.expires_at)<new Date()?'Vencido':'Vigente'}</td><td>{module.can_edit&&!g.revoked_at&&<button className="button secondary" onClick={()=>void revoke(g)}>Revocar</button>}</td></tr>)}</tbody></table></div>}<Pager data={grants.data} page={page} setPage={setPage}/></>}</section></>
}
type SupportRow = {
 id: string; version: number; title: string; description: string; priority: string; status: string;
 resolution: string; reporter_name: string; created_at: string;
 messages: { id: string; author_name: string; body: string; created_at: string }[];
}
const priorityLabels: Record<string,string> = {low:'Baja',normal:'Normal',high:'Alta'}
const supportLabels: Record<string,string> = {open:'Abierta',in_progress:'En curso',resolved:'Resuelta'}

function SupportStatus({status}:{status:string}) {
 return <span className={"support-status support-status-"+status}>{supportLabels[status] ?? status}</span>
}

function SupportPriority({priority}:{priority:string}) {
 return <span className={"support-priority support-priority-"+priority}>{priorityLabels[priority] ?? priority}</span>
}

function supportDate(value:string) {
 return new Date(value).toLocaleString('es-CO', {timeZone:'America/Bogota'})
}

function SupportWorkspace({business,module,record}:Context) {
 const client = useQueryClient(), navigate = useNavigate()
 const [page,setPage] = useState(1)
 const list = useQuery({
  queryKey:['business',business,'support','list',page], enabled:!record,
  queryFn:()=>api<Page<SupportRow>>(businessApi(business,'support/?page='+page)),
 })
 const detail = useQuery({
  queryKey:['business',business,'support',record], enabled:!!record && record!=='new',
  queryFn:()=>api<SupportRow>(businessApi(business,'support/'+record+'/')),
 })
 const base = businessPath(business,'support')
 if(record==='new') return module.can_edit ? <SupportForm business={business} onSaved={id=>{
  void client.invalidateQueries({queryKey:['business',business,'support']})
  navigate(base+'/'+id)
 }}/> : <Empty>Operación no disponible</Empty>
 if(record) return detail.isPending ? <Loading/> : detail.isError ? <ErrorMessage error={detail.error}/> :
  <SupportDetail key={detail.data.id} business={business} module={module} row={detail.data}/>

 return <>
  <div className="page-heading">
   <h1>Soporte interno</h1>
   {module.can_edit && <Link className="button primary" to={base+'/new'}><Plus/> Nueva solicitud</Link>}
  </div>
  <section className="panel">
   {list.isPending ? <Loading/> : list.isError ? <ErrorMessage error={list.error}/> : <>
    {list.data.results.length ? <div className="table-scroll support-table" tabIndex={0} role="region" aria-label="Solicitudes de soporte">
     <table>
      <thead><tr><th>Solicitud</th><th>Reportado por</th><th>Prioridad</th><th>Estado</th></tr></thead>
      <tbody>{list.data.results.map(row=><tr key={row.id}>
       <td><Link to={base+'/'+row.id} className="record-link">{row.title}</Link></td>
       <td>{row.reporter_name}</td>
       <td><SupportPriority priority={row.priority}/></td>
       <td><SupportStatus status={row.status}/></td>
      </tr>)}</tbody>
     </table>
    </div> : <Empty>No hay solicitudes</Empty>}
    <Pager data={list.data} page={page} setPage={setPage}/>
   </>}
  </section>
 </>
}

function SupportForm({business,onSaved}:{business:string;onSaved:(id:string)=>void}) {
 const [title,setTitle] = useState(''), [description,setDescription] = useState('')
 const [priority,setPriority] = useState('normal'), [error,setError] = useState<unknown>(), [busy,setBusy] = useState(false)
 async function submit(e:FormEvent) {
  e.preventDefault()
  setBusy(true)
  setError(undefined)
  try {
   const row = await api<SupportRow>(businessApi(business,'support/'),{
    method:'POST',body:JSON.stringify({title,description,priority}),
   })
   onSaved(row.id)
  } catch(e) {setError(e)} finally {setBusy(false)}
 }
 return <>
  <Link className="back-link" to={businessPath(business,'support')}><ChevronLeft/> Soporte interno</Link>
  <div className="page-heading"><h1>Nueva solicitud</h1></div>
  <section className="panel support-panel support-new-panel">
   {error!==undefined && <ErrorMessage error={error}/>}
   <form className="support-form" onSubmit={submit}>
    <label className="field">
     <span>Título</span>
     <input required maxLength={160} value={title} onChange={e=>setTitle(e.target.value)}/>
    </label>
    <label className="field">
     <span>Descripción</span>
     <textarea required rows={6} maxLength={12000} value={description} onChange={e=>setDescription(e.target.value)}/>
    </label>
    <label className="field support-priority-field">
     <span>Prioridad</span>
     <select value={priority} onChange={e=>setPriority(e.target.value)}>{Object.entries(priorityLabels).map(([id,name])=><option key={id} value={id}>{name}</option>)}</select>
    </label>
    <div className="support-actions">
     <button className="button primary" disabled={busy}>Crear solicitud</button>
    </div>
   </form>
  </section>
 </>
}

function SupportDetail({business,row,module}:{business:string;row:SupportRow;module:Module}) {
 const client = useQueryClient(), [body,setBody] = useState('')
 const [status,setStatus] = useState(row.status), [resolution,setResolution] = useState(row.resolution)
 const [error,setError] = useState<unknown>(), [busy,setBusy] = useState(false)
 async function save(e:FormEvent,action:string,data:unknown) {
  e.preventDefault()
  setBusy(true)
  setError(undefined)
  try {
   await mutate(business,'support/'+row.id+'/'+action,row.version,data)
   if(action==='message')setBody('')
   await client.invalidateQueries({queryKey:['business',business,'support']})
  } catch(e) {setError(e)} finally {setBusy(false)}
 }
 return <>
  <Link className="back-link" to={businessPath(business,'support')}><ChevronLeft/> Soporte interno</Link>
  <div className="page-heading support-detail-heading"><h1>{row.title}</h1></div>
  <div className="support-detail">
   <section className="panel support-panel support-ticket">
    <dl className="support-metadata">
     <div><dt>Estado</dt><dd><SupportStatus status={row.status}/></dd></div>
     <div><dt>Prioridad</dt><dd><SupportPriority priority={row.priority}/></dd></div>
     <div><dt>Reportado por</dt><dd>{row.reporter_name}</dd></div>
     <div><dt>Fecha de creación</dt><dd className="tabular-nums">{supportDate(row.created_at)}</dd></div>
    </dl>
    <div className="support-description">
     <h2>Descripción</h2>
     <p>{row.description}</p>
    </div>
    {row.resolution && <div className="support-description">
     <h2>Resolución</h2>
     <p>{row.resolution}</p>
    </div>}
   </section>
   {error!==undefined && <ErrorMessage error={error}/>}
   <div className={"support-detail-grid"+(module.can_edit&&module.can_administer?' support-has-management':'')}>
    <section className="panel support-panel">
     <h2>Conversación</h2>
     {row.messages.length ? <div className="support-message-list">
      {row.messages.map(m=><article className="support-message" key={m.id}>
       <div className="support-message-header">
        <strong>{m.author_name}</strong>
        <time dateTime={m.created_at} className="muted small tabular-nums">{supportDate(m.created_at)}</time>
       </div>
       <p>{m.body}</p>
      </article>)}
     </div> : <Empty>Aún no hay mensajes</Empty>}
     {module.can_edit && <form onSubmit={e=>void save(e,'message',{body})} className="support-form support-reply">
      <label className="field">
       <span>Mensaje</span>
       <textarea required rows={4} maxLength={12000} value={body} onChange={e=>setBody(e.target.value)}/>
      </label>
      <div className="support-actions">
       <button className="button primary" disabled={busy}>Añadir mensaje</button>
      </div>
     </form>}
    </section>
    {module.can_edit && module.can_administer && <section className="panel support-panel">
     <h2>Actualizar estado</h2>
     <form className="support-form support-state-form" onSubmit={e=>void save(e,'resolve',{status,resolution})}>
      <label className="field">
       <span>Estado</span>
       <select value={status} onChange={e=>setStatus(e.target.value)}>{Object.entries(supportLabels).map(([id,name])=><option key={id} value={id}>{name}</option>)}</select>
      </label>
      <label className="field">
       <span>Resolución</span>
       <textarea required={status==='resolved'} rows={4} maxLength={12000} value={resolution} onChange={e=>setResolution(e.target.value)}/>
      </label>
      <div className="support-actions">
       <button className="button secondary" disabled={busy}>Actualizar</button>
      </div>
     </form>
    </section>}
   </div>
  </div>
 </>
}
export function AdministrativeWorkspace(props:Context){
 switch(props.module.code){case 'folders':return <FolderWorkspace {...props}/>;case 'recurring_transactions':return <RecurringWorkspace {...props}/>;case 'extensions':return <ExtensionsWorkspace {...props}/>;case 'customer_portals':return <PortalWorkspace {...props}/>;default:return <SupportWorkspace {...props}/>}
}

type PortalData={business_name:string;customer_name:string;documents:{id:string;resource:string;reference:string;document_date:string|null;total:string|null;outstanding:string|null;currency_code:string;status:string}[]}
const portalLabels:Record<string,string>={sales_quotes:'Cotización',sales_orders:'Orden de venta',sales_invoices:'Factura',receipts:'Recibo',credit_notes:'Nota de crédito',delivery_notes:'Entrega'}
export function CustomerPortalPublic({portalId}:{portalId:string}){
 const [token,setToken]=useState(()=>new URLSearchParams(location.hash.slice(1)).get('token')??''),[error,setError]=useState<unknown>(),[busy,setBusy]=useState(false)
 const client=useQueryClient(),query=useQuery({queryKey:['public_portal',portalId],queryFn:()=>api<PortalData>('portal/'+portalId+'/'),retry:false})
 async function login(e:FormEvent){e.preventDefault();setBusy(true);setError(undefined);try{await api('portal/'+portalId+'/session/',{method:'POST',body:JSON.stringify({token})});history.replaceState(null,'',location.pathname);setToken('');await client.invalidateQueries({queryKey:['public_portal',portalId]})}catch(e){setError(e)}finally{setBusy(false)}}
 async function logout(){await api('portal/'+portalId+'/session/',{method:'DELETE'});await client.invalidateQueries({queryKey:['public_portal',portalId]})}
 return <div className="portal-page"><header className="portal-header"><strong>ExoticManager</strong>{query.data&&<button className="button secondary" onClick={()=>void logout()}>Cerrar acceso</button>}</header><main className="portal-main">{query.isPending?<Loading/>:query.data?<><h1>{query.data.business_name}</h1><p>Documentos de {query.data.customer_name}</p><section className="panel">{query.data.documents.length===0?<Empty>No hay documentos disponibles.</Empty>:<div className="table-scroll" tabIndex={0} role="region" aria-label="Documentos del cliente"><table><thead><tr><th>Documento</th><th>Fecha</th><th>Total</th><th>Saldo</th><th>PDF</th></tr></thead><tbody>{query.data.documents.map(row=><tr key={row.id}><td><strong>{row.reference}</strong><div className="muted small">{portalLabels[row.resource]??row.resource}</div></td><td>{row.document_date}</td><td>{row.total===null?'—':formatDecimal(row.total)+' '+row.currency_code}</td><td>{row.outstanding===null?'—':formatDecimal(row.outstanding)+' '+row.currency_code}</td><td><a className="icon-button" aria-label={'Descargar '+row.reference} href={'/api/v1/portal/'+portalId+'/documents/'+row.resource+'/'+row.id+'/'}><ArrowDownToLine/></a></td></tr>)}</tbody></table></div>}</section></>:<section className="panel portal-login"><h1>Portal de clientes</h1><p>Accede a los documentos compartidos por tu proveedor.</p>{error!==undefined&&<ErrorMessage error={error}/>}<form className="form-panel" onSubmit={login}><label className="field"><span>Clave de acceso</span><input type="password" autoComplete="off" required value={token} onChange={e=>setToken(e.target.value)}/></label><button className="button primary" disabled={busy}>Acceder</button></form></section>}</main></div>
}
