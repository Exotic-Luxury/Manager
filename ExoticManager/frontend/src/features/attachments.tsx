import { ArrowDownToLine, FileText, Plus, TrashBin } from '@gravity-ui/icons'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useRef, useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { api, businessApi, businessPath, type Module, type Page } from '../shared/api'
import type { components } from '../shared/generated'
import { Empty, ErrorMessage, Loading, Pager } from '../shared/ui'

type Attachment = components['schemas']['Attachment']
type LinkedDocument = { resource: string; id: string; canEdit: boolean }

function size(bytes: number) {
  if (bytes < 1024) return bytes + ' B'
  if (bytes < 1024 * 1024) return (bytes / 1024).toLocaleString('es-CO', { maximumFractionDigits: 1 }) + ' KB'
  return (bytes / (1024 * 1024)).toLocaleString('es-CO', { maximumFractionDigits: 1 }) + ' MiB'
}

export function AttachmentPanel({business, modules, document}: {
  business: string; modules: Module[]; document?: LinkedDocument
}) {
  const access = modules.find(module => module.code === 'attachments')
  const [page, setPage] = useState(1)
  const [error, setError] = useState<unknown>()
  const [busy, setBusy] = useState(false)
  const [file, setFile] = useState<File>()
  const input = useRef<HTMLInputElement>(null)
  const queryClient = useQueryClient()
  const params = new URLSearchParams({page: String(page)})
  if (document) {
    params.set('document_resource', document.resource)
    params.set('document_id', document.id)
  }
  const query = useQuery({
    queryKey: ['business', business, 'attachments', params.toString()],
    enabled: !!access,
    queryFn: () => api<Page<Attachment>>(businessApi(business, 'attachments/?' + params)),
  })
  if (!access) return null
  const canUpload = !!document && document.canEdit && access.can_edit
  async function add(event: FormEvent) {
    event.preventDefault()
    if (!file || !document || !canUpload) return
    if (file.size < 1 || file.size > 4 * 1024 * 1024) {
      setError(new Error('El archivo debe contener datos y no superar 4 MiB.'))
      return
    }
    setBusy(true); setError(undefined)
    try {
      const data = new FormData()
      data.append('file', file); data.append('document_resource', document.resource); data.append('document_id', document.id)
      await api(businessApi(business, 'attachments/'), {method: 'POST', body: data})
      setFile(undefined)
      if (input.current) input.current.value = ''
      setPage(1)
      await queryClient.invalidateQueries({ queryKey: ['business', business, 'attachments'] })
    } catch (err) { setError(err) } finally { setBusy(false) }
  }
  async function remove(row: Attachment) {
    if (!window.confirm('¿Eliminar el archivo ' + row.name + '?')) return
    setBusy(true); setError(undefined)
    try {
      await api(businessApi(business, 'attachments/' + row.id + '/'), {
        method: 'DELETE', headers: {'If-Match': '"' + row.version + '"'},
      })
      if (query.data?.results.length === 1 && page > 1) setPage(page - 1)
      await queryClient.invalidateQueries({queryKey: ['business', business, 'attachments']})
    } catch (err) { setError(err) } finally { setBusy(false) }
  }
  const label = (resource: string) => modules.find(module => module.code === resource)?.label ?? 'Archivo histórico'
  return <section className="attachments-section no-print" aria-label="Adjuntos">
    <div className="section-heading"><h2>{document ? 'Documentos de respaldo' : 'Archivos'}</h2>
      {query.data&&<span className="muted">{query.data.count} {query.data.count===1?'archivo':'archivos'}</span>}
    </div>
    <div className="panel">
      {canUpload&&<form className="attachment-upload" onSubmit={add}>
        <label className="field"><span>Adjuntar archivo (máximo 4 MiB)</span>
          <span className="attachment-picker"><span className="button secondary">Seleccionar archivo</span>
            <span className="muted">{file?.name??'Ningún archivo seleccionado'}</span>
            <input className="sr-only" aria-label="Adjuntar archivo (máximo 4 MiB)" ref={input} type="file" required onChange={e=>setFile(e.target.files?.[0])}/>
          </span>
        </label>
        <button className="button primary" disabled={!file||busy}><Plus/> Adjuntar</button>
      </form>}
      {!document&&<div className="attachment-note">Carga archivos desde el registro al que pertenecen.</div>}
      {error!==undefined&&<ErrorMessage error={error}/>}
      {query.isPending?<Loading/>:query.isError?<ErrorMessage error={query.error}/>:<>
        {!query.data.results.length?<Empty>No hay archivos adjuntos.</Empty>:<div className="table-scroll" tabIndex={0} role="region" aria-label="Archivos adjuntos"><table>
          <thead><tr><th>Archivo</th>{!document&&<th>Registro</th>}<th>Origen</th><th className="numeric">Tamaño</th><th>Acciones</th></tr></thead>
          <tbody>{query.data.results.map(row=><tr key={row.id}>
            <td><span className="attachment-name"><FileText aria-hidden="true"/>{row.name}</span></td>
            {!document&&<td>{row.document_id?<Link className="record-link" to={businessPath(business,row.document_resource+'/'+row.document_id)}>{label(row.document_resource)}</Link>:'Archivo de empresa'}</td>}
            <td>{row.kind==='upload'?'Cargado':'Migrado'}</td><td className="numeric">{size(row.size)}</td>
            <td><div className="attachment-actions">
              <a className="icon-button" aria-label={'Descargar '+row.name} href={'/api/v1/'+businessApi(business,'attachments/'+row.id+'/download/')} download><ArrowDownToLine/></a>
              {row.can_remove&&<button className="icon-button" type="button" disabled={busy} aria-label={'Eliminar '+row.name} onClick={()=>void remove(row)}><TrashBin/></button>}
            </div></td>
          </tr>)}</tbody>
        </table></div>}
        <Pager data={query.data} page={page} setPage={setPage}/>
      </>}
    </div>
  </section>
}

export function AttachmentsWorkspace({business,modules}: {business:string; modules:Module[]}) {
  return <><div className="page-heading"><div><p className="section-label">General</p><h1>Adjuntos</h1></div></div>
    <AttachmentPanel business={business} modules={modules}/>
  </>
}
