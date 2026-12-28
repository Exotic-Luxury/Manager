import { ArrowDownToLine, Plus } from '@gravity-ui/icons'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { api, businessApi, type Module, type Page } from '../shared/api'
import type { components } from '../shared/generated'
import { Empty, ErrorMessage, Loading, Pager } from '../shared/ui'

type Backup=components['schemas']['Backup']
type Restore=components['schemas']['Restore']
const statusLabels: Record<string,string>={pending:'Pendiente',running:'En curso',succeeded:'Completado',failed:'Fallido'}
const dateTime=(value?:string|null)=>value?new Date(value).toLocaleString('es-CO'):'—'
const size=(value?:number|null)=>value!=null?`${(value/1024/1024).toFixed(2)} MiB`:'—'

export function BackupsWorkspace({business,module}:{business:string;module:Module}){
  const [page,setPage]=useState(1),[restorePage,setRestorePage]=useState(1),[busy,setBusy]=useState(false),[error,setError]=useState<unknown>()
  const client=useQueryClient()
  const backups=useQuery({queryKey:['business',business,'backups',page],queryFn:()=>api<Page<Backup>>(businessApi(business,`backups/?page=${page}`)),refetchInterval:5000})
  const restorations=useQuery({queryKey:['business',business,'backups','restore_jobs',restorePage],queryFn:()=>api<Page<Restore>>(businessApi(business,`restore_jobs/?page=${restorePage}`)),refetchInterval:5000})
  async function request(id?:string){
    if(id&&!window.confirm('¿Restaurar esta copia en una nueva base aislada para comprobar su integridad?'))return
    setBusy(true);setError(undefined)
    try{await api(businessApi(business,id?`backups/${id}/restore/`:'backups/'),{method:'POST',body:'{}'});setPage(1);setRestorePage(1);await client.invalidateQueries({queryKey:['business',business,'backups']})}
    catch(failure){setError(failure)}finally{setBusy(false)}
  }
  return <><div className="page-heading"><div><p className="section-label">Administración del sistema</p><h1>Copias y recuperación</h1></div>{module.can_edit&&<button className="button primary" disabled={busy} onClick={()=>void request()}><Plus/> Crear copia</button>}</div>
    <p className="muted mb-5">Cada copia contiene todas las empresas de la base PostgreSQL. Las restauraciones se ejecutan en bases aisladas y comprueban las huellas de las tablas y la integridad contable.</p>
    {error!=null&&<ErrorMessage error={error}/>}
    <section className="panel" aria-labelledby="backup-list"><div className="table-toolbar"><h2 id="backup-list">Copias solicitadas desde esta empresa</h2></div>{backups.isPending?<Loading/>:backups.isError?<ErrorMessage error={backups.error}/>:<>
      <div className="table-scroll" tabIndex={0} role="region" aria-label="Copias de seguridad"><table><thead><tr><th>Solicitud</th><th>Estado</th><th>Tamaño</th><th>SHA-256</th><th>Acciones</th></tr></thead><tbody>{backups.data.results.map(row=><tr key={row.id}><td>{dateTime(row.created_at)}</td><td><span className="status-tag">{statusLabels[row.status]}</span>{row.error&&<p className="muted">{row.error}</p>}</td><td>{size(row.file_size)}</td><td><code title={row.sha256}>{row.sha256?row.sha256.slice(0,12)+'…':'—'}</code></td><td>{row.status==='succeeded'&&<><a className="button plain" href={'/api/v1/'+businessApi(business,`backups/${row.id}/download/`)}><ArrowDownToLine/> Descargar</a>{module.can_edit&&<button className="button secondary" disabled={busy} onClick={()=>void request(row.id)}>Restaurar en base aislada</button>}</>}</td></tr>)}</tbody></table></div>
      {!backups.data.results.length&&<Empty>No hay copias solicitadas.</Empty>}<Pager data={backups.data} page={page} setPage={setPage}/></>}
    </section>
    <section className="panel mt-5" aria-labelledby="restore-list"><div className="table-toolbar"><h2 id="restore-list">Restauraciones</h2></div>{restorations.isPending?<Loading/>:restorations.isError?<ErrorMessage error={restorations.error}/>:<>
      <div className="table-scroll" tabIndex={0} role="region" aria-label="Restauraciones de seguridad"><table><thead><tr><th>Solicitud</th><th>Estado</th><th>Base recuperada</th><th>Comprobación</th></tr></thead><tbody>{restorations.data.results.map(row=><tr key={row.id}><td>{dateTime(row.created_at)}</td><td><span className="status-tag">{statusLabels[row.status]}</span>{row.error&&<p className="muted">{row.error}</p>}</td><td>{row.target_database||'—'}</td><td>{row.status==='succeeded'?'Tablas y contabilidad verificadas':'—'}</td></tr>)}</tbody></table></div>
      {!restorations.data.results.length&&<Empty>No hay restauraciones solicitadas.</Empty>}<Pager data={restorations.data} page={restorePage} setPage={setRestorePage}/></>}
    </section>
  </>
}
