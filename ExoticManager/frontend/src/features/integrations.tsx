import { ArrowRotateRight, ChevronLeft, ChevronRight, Copy, Plus, Key } from '@gravity-ui/icons'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { api, businessApi, businessPath, type Module, type Page } from '../shared/api'
import type { components } from '../shared/generated'
import { DetailDialog, Empty, ErrorMessage, Loading, Pager } from '../shared/ui'
import { RelationControl } from './catalogs'

type Schema=components['schemas']
type Subscription=Schema['Subscription']
type Delivery=Schema['Delivery']
type DeliveryDetail=Schema['DeliveryDetail']
type Credential=Schema['Credential']
type EventCatalog=Schema['EventCatalog']
type Context={business:string;module:Module}
type IntegrationTab='subscriptions'|'deliveries'|'events'|'credentials'
const tabs:Record<IntegrationTab,string>={subscriptions:'Suscripciones',deliveries:'Entregas',events:'Eventos',credentials:'Credenciales API'}
const endpoint=(business:string,path:string)=>businessApi(business,'integrations/'+path)
const path=(business:string,tab:IntegrationTab,id?:string)=>businessPath(business,'integrations'+(id?'/'+id:''))+'?tab='+tab
const time=(value?:string|null)=>value?new Date(value).toLocaleString('es-CO',{timeZone:'America/Bogota'}):'—'
const states:Record<string,string>={pending:'Pendiente',processing:'En proceso',succeeded:'Entregado',failed:'Fallido',active:'Activa',inactive:'Inactiva',revoked:'Revocada',expired:'Caducada'}
function State({value}:{value:string}){
  return <span className={'status-tag '+(['active','succeeded'].includes(value)?'active':['failed','revoked'].includes(value)?'partial':'')}>{states[value]??value}</span>
}
function Version(number:number){return {'If-Match':'"'+number+'"'}}
const eventGroups=[['customer','Clientes'],['sales_quote','Cotizaciones de venta'],['sales_order','Órdenes de venta'],['purchase_quote','Cotizaciones de compra'],['purchase_order','Órdenes de compra'],['sales_invoice','Facturas de venta'],['purchase_invoice','Facturas de compra'],['payment','Pagos'],['receipt','Recibos']]
const actionNames:Record<string,string>={created:'Creación',updated:'Edición',posted:'Contabilización',reversed:'Reversión',deleted:'Eliminación',archived:'Archivo',cancelled:'Cancelación',status_changed:'Cambio de estado',balance_changed:'Cambio de saldo'}
function eventName(value:string){
  const group=eventGroups.find(([prefix])=>value.startsWith(prefix+'_'))
  return group?group[1]+' · '+(actionNames[value.slice(group[0].length+1)]??value):value
}
function useIntegrationCatalog(business:string){
  return useQuery({queryKey:['business',business,'integrations','catalog'],queryFn:()=>api<EventCatalog>(endpoint(business,'catalog/'))})
}
function randomSecret(){
  return Array.from(crypto.getRandomValues(new Uint8Array(32)),part=>part.toString(16).padStart(2,'0')).join('')
}

function Overview({business,module}:Context){
  const qc=useQueryClient(),[error,setError]=useState<unknown>(),[busy,setBusy]=useState(false)
  const metrics=useQuery({queryKey:['business',business,'integrations','metrics'],queryFn:()=>api<Schema['IntegrationMetrics']>(endpoint(business,'metrics/')),refetchInterval:10000})
  const settings=useQuery({queryKey:['business',business,'integrations','settings'],queryFn:()=>api<Schema['WebhookSettings']>(endpoint(business,'settings/'))})
  async function pause(){
    if(!settings.data)return
    const paused=!settings.data.delivery_paused
    if(!window.confirm(paused?'¿Pausar las entregas? Los nuevos eventos se registrarán sin generar webhooks hasta reanudar.':'¿Reanudar la entrega de webhooks futuros y pendientes?'))return
    setBusy(true);setError(undefined)
    try{
      await api(endpoint(business,'settings/'),{method:'PATCH',headers:Version(settings.data.version),body:JSON.stringify({delivery_paused:paused})})
      await qc.invalidateQueries({queryKey:['business',business,'integrations']})
    }catch(e){setError(e)}finally{setBusy(false)}
  }
  return <section className="integration-overview">
    <div className="integration-topline">
      <span className={'status-tag '+(metrics.data?.worker_alive?'active':'partial')}>{metrics.isPending?'Consultando worker…':metrics.data?.worker_alive?'Worker activo':'Worker sin actividad reciente'}</span>
      {settings.data&&<span className={'status-tag '+(!settings.data.delivery_paused?'active':'partial')}>{settings.data.delivery_paused?'En mantenimiento':'Entregas habilitadas'}</span>}
      {module.can_edit&&settings.data&&<button className="button secondary ml-auto" disabled={busy} onClick={()=>void pause()}>{settings.data.delivery_paused?'Reanudar webhooks':'Pausar webhooks'}</button>}
    </div>
    {error!==undefined&&<ErrorMessage error={error}/>}
    {metrics.isError?<ErrorMessage error={metrics.error}/>:metrics.data&&<div className="integration-metrics">
      {[['Pendientes',metrics.data.pending],['En proceso',metrics.data.processing],['Entregados',metrics.data.succeeded],['Fallidos',metrics.data.failed],
        ['Eventos sin aviso',metrics.data.events_waiting_notification],['Mayor espera',metrics.data.oldest_pending_seconds==null?'—':metrics.data.oldest_pending_seconds+' s']].map(([label,value])=>
        <div className="panel integration-stat" key={label}><span>{label}</span><strong>{value}</strong></div>)}
    </div>}
  </section>
}

function SubscriptionForm({business,module,record}:Context&{record?:Subscription}){
  const catalog=useIntegrationCatalog(business),navigate=useNavigate(),qc=useQueryClient()
  const [name,setName]=useState(record?.name??''),[url,setUrl]=useState(record?.url??'')
  const [secret,setSecret]=useState(''),[showSecret,setShowSecret]=useState(false),[events,setEvents]=useState(record?.event_types??[])
  const [active,setActive]=useState(record?.is_active??true)
  const [busy,setBusy]=useState(false),[error,setError]=useState<unknown>()
  const [rotate,setRotate]=useState(false),[newSecret,setNewSecret]=useState('')
  function toggle(value:string){setEvents(previous=>previous.includes(value)?previous.filter(e=>e!==value):[...previous,value])}
  async function submit(e:FormEvent){
    e.preventDefault();setBusy(true);setError(undefined)
    try{
      await api<Subscription>(endpoint(business,'webhook_subscriptions/'+(record?record.id+'/':'')),{method:record?'PATCH':'POST',
        headers:record?Version(record.version):{},body:JSON.stringify({name,url,event_types:events,is_active:active,...(record?{}:{secret})})})
      await qc.invalidateQueries({queryKey:['business',business,'integrations']})
      setSecret('');navigate(path(business,'subscriptions'))
    }catch(e){setError(e)}finally{setBusy(false)}
  }
  async function rotateSecret(e:FormEvent){
    e.preventDefault()
    if(!record||!window.confirm('¿Rotar el secreto de esta suscripción?'))return
    setBusy(true);setError(undefined)
    try{
      await api(endpoint(business,'webhook_subscriptions/'+record.id+'/rotate_secret/'),{method:'POST',headers:Version(record.version),body:JSON.stringify({secret:newSecret})})
      await qc.invalidateQueries({queryKey:['business',business,'integrations']})
      setNewSecret('');setRotate(false)
    }catch(e){setError(e)}finally{setBusy(false)}
  }
  return <><Link className="back-link" to={path(business,'subscriptions')}><ChevronLeft/> Suscripciones</Link>
    <div className="page-heading"><h2>{record?'Editar suscripción':'Nueva suscripción'}</h2></div>
    <form className="panel document-form" onSubmit={submit}>
      {error!==undefined&&<ErrorMessage error={error}/>}
      <fieldset disabled={busy||!module.can_edit}>
        <div className="form-grid">
          <label className="field"><span>Nombre</span><input required maxLength={128} value={name} onChange={e=>setName(e.target.value)}/></label>
          <label className="field"><span>URL del receptor</span><input required type="url" maxLength={2048} placeholder="https://…" value={url} onChange={e=>setUrl(e.target.value)}/></label>
          {!record&&<label className="field"><span>Secreto de firma</span><div className="secret-control"><input aria-label="Secreto de firma" required type={showSecret?'text':'password'} minLength={24} maxLength={96} autoComplete="new-password" value={secret} onChange={e=>setSecret(e.target.value)}/><button type="button" className="button secondary" onClick={()=>{setSecret(randomSecret());setShowSecret(true)}}>Generar</button><button type="button" className="button plain" onClick={()=>setShowSecret(!showSecret)}>{showSecret?'Ocultar':'Mostrar'}</button></div></label>}
          <label className="checkbox-line"><input type="checkbox" checked={active} onChange={e=>setActive(e.target.checked)}/> Suscripción activa</label>
        </div>
        {record&&<p className="muted mt-4">Última rotación del secreto: {time(record.secret_updated_at)}</p>}
        <div className="document-section-heading"><h3>Eventos suscritos</h3><span className="muted">{events.length} seleccionados</span></div>
        {catalog.isPending?<Loading/>:catalog.isError?<ErrorMessage error={catalog.error}/>:<div className="event-group-grid">{eventGroups.map(([prefix,label])=>{
          const group=catalog.data.event_types.filter(x=>x.startsWith(prefix+'_'))
          return <div className="event-group" key={prefix}><strong>{label}</strong>{group.map(value=><label className="checkbox-line" key={value}><input type="checkbox" checked={events.includes(value)} onChange={()=>toggle(value)}/>{actionNames[value.slice(prefix.length+1)]??value}</label>)}</div>
        })}</div>}
      </fieldset>
      <div className="form-actions justify-end">{record&&module.can_edit&&<button type="button" className="button secondary mr-auto" onClick={()=>setRotate(!rotate)}><Key/> Rotar secreto</button>}
        <Link className="button secondary" to={path(business,'subscriptions')}>Cancelar</Link>{module.can_edit&&<button className="button primary" disabled={busy||!events.length}>Guardar suscripción</button>}</div>
    </form>
    {rotate&&record&&<form className="panel form-panel mt-5" onSubmit={rotateSecret}><h3>Rotación del secreto</h3><label className="field mt-4"><span>Nuevo secreto</span><div className="secret-control"><input aria-label="Nuevo secreto" type={showSecret?'text':'password'} required minLength={24} maxLength={96} autoComplete="new-password" value={newSecret} onChange={e=>setNewSecret(e.target.value)}/><button type="button" className="button secondary" onClick={()=>{setNewSecret(randomSecret());setShowSecret(true)}}>Generar</button><button type="button" className="button plain" onClick={()=>setShowSecret(!showSecret)}>{showSecret?'Ocultar':'Mostrar'}</button></div></label>
      <div className="form-actions justify-end"><button className="button secondary" type="button" onClick={()=>{setRotate(false);setNewSecret('')}}>Cancelar</button><button className="button primary" disabled={busy}>Confirmar rotación</button></div></form>}
  </>
}

function Subscriptions({business,module,record}:Context&{record?:string}){
  const [page,setPage]=useState(1)
  const list=useQuery({queryKey:['business',business,'integrations','subscriptions',page],enabled:!record,queryFn:()=>api<Page<Subscription>>(endpoint(business,'webhook_subscriptions/?page='+page))})
  const detail=useQuery({queryKey:['business',business,'integrations','subscription',record],enabled:!!record&&record!=='new',queryFn:()=>api<Subscription>(endpoint(business,'webhook_subscriptions/'+record+'/'))})
  if(record==='new')return <SubscriptionForm business={business} module={module}/>
  if(record){
    if(detail.isPending)return <Loading/>
    if(detail.isError)return <ErrorMessage error={detail.error}/>
    return <SubscriptionForm key={detail.data.id} business={business} module={module} record={detail.data}/>
  }
  return <div className="panel"><div className="table-toolbar justify-between"><div><h3>Destinos registrados</h3><span className="muted">Seleccione los eventos que recibirá cada integración.</span></div>
    {module.can_edit&&<Link className="button primary" to={path(business,'subscriptions','new')}><Plus/> Nueva suscripción</Link>}</div>
    {list.isPending?<Loading/>:list.isError?<ErrorMessage error={list.error}/>:<><div className="table-scroll" tabIndex={0} role="region" aria-label="Suscripciones de webhook"><table><thead><tr><th>Nombre</th><th>URL del receptor</th><th>Eventos</th><th>Estado</th><th></th></tr></thead><tbody>
    {list.data.results.map(row=><tr key={row.id}><td><Link className="record-link" to={path(business,'subscriptions',row.id)}>{row.name}</Link></td><td className="integration-url">{row.url}</td><td>{row.event_types.length}</td><td><State value={row.is_active?'active':'inactive'}/></td>
      <td><Link className="icon-button" aria-label={'Editar '+row.name} to={path(business,'subscriptions',row.id)}><ChevronRight/></Link></td></tr>)}
    </tbody></table></div>{!list.data.results.length&&<Empty>Aún no hay suscripciones configuradas.</Empty>}<Pager data={list.data} page={page} setPage={setPage}/></>}
  </div>
}
function DeliveryView({business,module,record}:Context&{record:string}){
  const qc=useQueryClient(),[error,setError]=useState<unknown>(),[busy,setBusy]=useState(false)
  const detail=useQuery({queryKey:['business',business,'integrations','delivery',record],queryFn:()=>api<DeliveryDetail>(endpoint(business,'deliveries/'+record+'/')),refetchInterval:10000})
  async function retry(){
    if(!detail.data||!window.confirm('¿Programar el reenvío de esta entrega?'))return
    setBusy(true);setError(undefined)
    try{
      await api(endpoint(business,'deliveries/'+record+'/retry/'),{method:'POST',headers:Version(detail.data.version),body:'{}'})
      await qc.invalidateQueries({queryKey:['business',business,'integrations']})
    }catch(e){setError(e)}finally{setBusy(false)}
  }
  if(detail.isPending)return <Loading/>
  if(detail.isError)return <ErrorMessage error={detail.error}/>
  const row=detail.data
  return <><Link className="back-link" to={path(business,'deliveries')}><ChevronLeft/> Entregas</Link>
    <div className="page-heading"><div><h2>{eventName(row.event_type)}</h2><p className="muted">{row.subscription_name}</p></div>
      {module.can_edit&&row.status==='failed'&&<button className="button primary" disabled={busy} onClick={()=>void retry()}><ArrowRotateRight/> Reenviar entrega</button>}</div>
    {error!==undefined&&<ErrorMessage error={error}/>}
    <div className="panel document-form"><dl className="details"><dt>Estado</dt><dd><State value={row.status}/></dd><dt>Evento</dt><dd className="mono break-all">{row.event_id}</dd>
      <dt>Intentos</dt><dd>{row.attempts}</dd><dt>Próximo intento</dt><dd>{row.status==='pending'?time(row.available_at):'—'}</dd><dt>Completado</dt><dd>{time(row.completed_at)}</dd>
      {row.last_error&&<><dt>Último error</dt><dd>{row.last_error}</dd></>}</dl></div>
    <div className="panel mt-5"><div className="table-toolbar"><h3>Historial de intentos</h3></div><div className="table-scroll" tabIndex={0} role="region" aria-label="Historial de intentos"><table><thead><tr><th>Intento</th><th>Inicio</th><th>Finalización</th><th>HTTP</th><th>Duración</th><th>Resultado</th></tr></thead><tbody>
      {row.history.map(attempt=><tr key={attempt.attempt_number}><td>{attempt.attempt_number}</td><td>{time(attempt.created_at)}</td><td>{time(attempt.finished_at)}</td><td>{attempt.status_code??'—'}</td>
        <td>{attempt.duration_ms==null?'—':attempt.duration_ms+' ms'}</td><td>{attempt.error|| (attempt.finished_at?'Entregado':'En proceso')}</td></tr>)}</tbody></table></div>{!row.history.length&&<Empty>Aún no se ha realizado ningún intento.</Empty>}</div>
    <div className="panel document-form mt-5"><h3>Datos del evento</h3><pre className="audit-json">{JSON.stringify(row.event_data,null,2)}</pre></div>
  </>
}
function Deliveries({business,module,record}:Context&{record?:string}){
  const catalog=useIntegrationCatalog(business)
  const [status,setStatus]=useState(''),[subscription,setSubscription]=useState(''),[event,setEvent]=useState('')
  const [filters,setFilters]=useState<Record<string,string>>({}),[page,setPage]=useState(1)
  const query=useQuery({queryKey:['business',business,'integrations','deliveries',filters,page],enabled:!record,
    queryFn:()=>api<Page<Delivery>>(endpoint(business,'deliveries/?'+new URLSearchParams({...filters,page:String(page)}))),refetchInterval:10000})
  if(record)return <DeliveryView business={business} module={module} record={record}/>
  return <div className="panel"><form className="table-toolbar" onSubmit={e=>{e.preventDefault();setFilters(Object.fromEntries(Object.entries({status,subscription_id:subscription,event_type:event}).filter(([,v])=>v)));setPage(1)}}>
    <label className="field"><span>Estado</span><select value={status} onChange={e=>setStatus(e.target.value)}><option value="">Todos</option>{['pending','processing','succeeded','failed'].map(s=><option key={s} value={s}>{states[s]}</option>)}</select></label>
    <RelationControl business={business} endpoint="integrations/webhook_subscriptions" label="Suscripción" value={subscription} onChange={setSubscription}/>
    <label className="field"><span>Evento</span><select value={event} onChange={e=>setEvent(e.target.value)}><option value="">Todos</option>{catalog.data?.event_types.map(e=><option value={e} key={e}>{eventName(e)}</option>)}</select></label>
    <button className="button secondary">Buscar</button></form>
    {query.isPending?<Loading/>:query.isError?<ErrorMessage error={query.error}/>:<><div className="table-scroll" tabIndex={0} role="region" aria-label="Entregas de webhook"><table><thead><tr><th>Evento</th><th>Suscripción</th><th>Estado</th><th>Intentos</th><th>Fecha</th><th></th></tr></thead><tbody>{query.data.results.map(row=>
      <tr key={row.id}><td><Link className="record-link" to={path(business,'deliveries',row.id)}>{eventName(row.event_type)}</Link>{row.last_error&&<div className="muted text-xs">{row.last_error}</div>}</td><td>{row.subscription_name}</td><td><State value={row.status}/></td><td>{row.attempts}</td><td>{time(row.created_at)}</td>
        <td><Link className="icon-button" aria-label={'Abrir entrega '+row.id} to={path(business,'deliveries',row.id)}><ChevronRight/></Link></td></tr>)}</tbody></table></div>
      {!query.data.results.length&&<Empty>Sin entregas para los filtros seleccionados.</Empty>}<Pager data={query.data} page={page} setPage={setPage}/></>}
  </div>
}
function Events({business}:Context){
  const [page,setPage]=useState(1),[event,setEvent]=useState(''),[filter,setFilter]=useState(''),[selected,setSelected]=useState<Schema['DomainEvent']>()
  const query=useQuery({queryKey:['business',business,'integrations','events',filter,page],queryFn:()=>api<Page<Schema['DomainEvent']>>(endpoint(business,'events/?'+new URLSearchParams({page:String(page),...(filter?{event_type:filter}:{})})))})
  return <><div className="panel"><form className="table-toolbar" onSubmit={e=>{e.preventDefault();setFilter(event);setPage(1)}}>
    <label className="field"><span>Tipo de evento exacto</span><input value={event} placeholder="sales_invoice_posted" onChange={e=>setEvent(e.target.value)}/></label><button className="button secondary">Buscar</button></form>
    {query.isPending?<Loading/>:query.isError?<ErrorMessage error={query.error}/>:<><div className="table-scroll" tabIndex={0} role="region" aria-label="Eventos de integración"><table><thead><tr><th>Fecha</th><th>Evento</th><th>Agregado</th><th>Versión</th><th>Notificación</th><th></th></tr></thead><tbody>
      {query.data.results.map(row=><tr key={row.id}><td>{time(row.created_at)}</td><td>{eventName(row.event_type)}</td><td className="mono">{row.aggregate_id.slice(0,8)}…</td><td>{row.aggregate_version}</td>
        <td><State value={row.notified_at?'succeeded':'pending'}/></td><td><button className="button plain" aria-haspopup="dialog" onClick={()=>setSelected(row)}>Ver datos</button></td></tr>)}</tbody></table></div>
      {!query.data.results.length&&<Empty>No hay eventos registrados.</Empty>}<Pager data={query.data} page={page} setPage={setPage}/></>}
  </div>{selected&&<DetailDialog title={eventName(selected.event_type)} subtitle="Datos del evento" onClose={()=>setSelected(undefined)}>
    <p className="mono break-all mb-3">{selected.id}</p><pre className="history-json" role="region" aria-label="Datos JSON del evento" tabIndex={0}>{JSON.stringify(selected.data,null,2)}</pre></DetailDialog>}</>
}
function Credentials({business,module}:Context){
  const qc=useQueryClient(),catalog=useIntegrationCatalog(business)
  const modules=useQuery({queryKey:['business',business,'modules'],queryFn:()=>api<Module[]>(businessApi(business,'modules/'))})
  const [creating,setCreating]=useState(false),[name,setName]=useState(''),[expires,setExpires]=useState('')
  const [scopes,setScopes]=useState<Record<string,boolean>>({}),[secret,setSecret]=useState('')
  const [copied,setCopied]=useState(false),[error,setError]=useState<unknown>(),[busy,setBusy]=useState(false)
  const list=useQuery({queryKey:['business',business,'integrations','credentials'],queryFn:()=>api<Page<Credential>>(endpoint(business,'credentials/?page_size=100'))})
  async function create(e:FormEvent){
    e.preventDefault();setError(undefined);setBusy(true)
    try{
      const result=await api<Schema['CredentialSecret']>(endpoint(business,'credentials/'),{method:'POST',body:JSON.stringify({name,scopes:Object.entries(scopes).map(([module,can_write])=>({module,can_write})),...(expires?{expires_at:new Date(expires+'T23:59:59-05:00').toISOString()}:{})})})
      setSecret(result.token);setCopied(false);setCreating(false);setName('');setScopes({});setExpires('')
      await qc.invalidateQueries({queryKey:['business',business,'integrations']})
    }catch(e){setError(e)}finally{setBusy(false)}
  }
  async function action(row:Credential,operation:'rotate'|'revoke'){
    if(!window.confirm(operation==='revoke'?'¿Revocar esta credencial?':'¿Rotar esta credencial e invalidar el token anterior?'))return
    setError(undefined);setBusy(true)
    try{
      const result=await api<Credential|Schema['CredentialSecret']>(endpoint(business,'credentials/'+row.id+'/'+operation+'/'),{method:'POST',headers:Version(row.version),body:'{}'})
      if('token'in result){setSecret(result.token);setCopied(false)}
      await qc.invalidateQueries({queryKey:['business',business,'integrations']})
    }catch(e){setError(e)}finally{setBusy(false)}
  }
  const allowed=(modules.data??[]).filter(m=>catalog.data?.modules.includes(m.code))
  return <>{!creating&&!secret&&error!==undefined&&<ErrorMessage error={error}/>}
    {secret&&<DetailDialog title="Token de servicio" subtitle="Cópialo ahora. No volverá a mostrarse." onClose={()=>{setSecret('');setCopied(false);setError(undefined)}}>{error!==undefined&&<ErrorMessage error={error}/>}
      <div className="secret-control"><input aria-label="Token de servicio" className="mono" value={secret} readOnly/><button className="button primary" onClick={async()=>{try{await navigator.clipboard.writeText(secret);setCopied(true)}catch(e){setError(e)}}}><Copy/> {copied?'Copiado':'Copiar'}</button></div>
      <p className="muted mt-3">Usa la cabecera Authorization: Bearer seguida del token.</p><div className="form-actions justify-end"><button className="button secondary" onClick={()=>{setSecret('');setCopied(false);setError(undefined)}}>Cerrar</button></div></DetailDialog>}
    <div className="panel mt-4"><div className="table-toolbar justify-between"><div><h3>Acceso de servicio</h3><span className="muted">Credenciales por empresa y módulo con vencimiento y permisos.</span></div>
      {module.can_edit&&<button className="button primary" disabled={busy} aria-haspopup="dialog" onClick={()=>{setError(undefined);setCreating(true)}}><Plus/> Nueva credencial</button>}</div>
      {list.isPending?<Loading/>:list.isError?<ErrorMessage error={list.error}/>:<><div className="table-scroll" tabIndex={0} role="region" aria-label="Credenciales de servicio"><table><thead><tr><th>Nombre</th><th>Permisos</th><th>Estado</th><th>Vencimiento</th><th>Último uso</th><th>Acciones</th></tr></thead><tbody>
        {list.data.results.map(row=>{const active=!row.revoked_at&&Date.parse(row.expires_at)>Date.now();return <tr key={row.id}><td>{row.name}</td><td>{row.scopes.length} módulos</td><td><State value={row.revoked_at?'revoked':active?'active':'expired'}/></td><td>{time(row.expires_at)}</td><td>{time(row.last_used_at)}</td><td>{active&&module.can_edit&&<div className="document-actions"><button className="button plain" disabled={busy} onClick={()=>void action(row,'rotate')}>Rotar</button><button className="button plain" disabled={busy} onClick={()=>void action(row,'revoke')}>Revocar</button></div>}</td></tr>})}
      </tbody></table></div>{!list.data.results.length&&<Empty>No hay credenciales de servicio.</Empty>}</>}
    </div>
    {creating&&<DetailDialog title="Nueva credencial" onClose={()=>{setCreating(false);setError(undefined)}}><form onSubmit={create}>{error!==undefined&&<ErrorMessage error={error}/>}<div className="form-grid">
      <label className="field"><span>Nombre</span><input required maxLength={128} value={name} onChange={e=>setName(e.target.value)}/></label>
      <label className="field"><span>Vencimiento (90 días si se deja vacío)</span><input type="date" value={expires} onChange={e=>setExpires(e.target.value)}/></label>
      </div><div className="document-section-heading"><h3>Permisos por módulo</h3></div>
      <div className="credential-scopes">{allowed.map(m=><div className="scope-row" key={m.code}>
        <label className="checkbox-line"><input type="checkbox" checked={m.code in scopes} onChange={e=>setScopes(previous=>{const next={...previous};if(e.target.checked)next[m.code]=false;else delete next[m.code];return next})}/>{m.label}</label>
        <label className="checkbox-line"><input type="checkbox" disabled={!(m.code in scopes)||!m.can_edit} checked={scopes[m.code]===true} onChange={e=>setScopes(previous=>({...previous,[m.code]:e.target.checked}))}/> Escritura</label>
      </div>)}</div>
      <div className="form-actions justify-end"><button type="button" className="button secondary" onClick={()=>{setCreating(false);setError(undefined)}}>Cancelar</button><button className="button primary" disabled={busy||!Object.keys(scopes).length}>Crear credencial</button></div>
    </form></DetailDialog>}
  </>
}

export function IntegrationsWorkspace({business,module,record}:Context&{record?:string}){
  const [params]=useSearchParams()
  const tab=(Object.keys(tabs).includes(params.get('tab')??'')?params.get('tab'):'subscriptions') as IntegrationTab
  return <><div className="page-heading"><div><h1>Integraciones y webhooks</h1><p className="muted">Supervisa entregas, eventos y credenciales de acceso.</p></div></div>
    {!record&&<Overview business={business} module={module}/>}
    <nav className="finance-tabs" aria-label="Integraciones">{(Object.keys(tabs)as IntegrationTab[]).map(key=><Link key={key} className={tab===key?'selected':''} aria-current={tab===key?'page':undefined} to={path(business,key)}>{tabs[key]}</Link>)}</nav>
    <div key={tab+record}>{tab==='subscriptions'?<Subscriptions business={business} module={module} record={record}/>:tab==='deliveries'?<Deliveries business={business} module={module} record={record}/>:tab==='events'?<Events business={business} module={module}/>:<Credentials business={business} module={module}/>}</div>
  </>
}
