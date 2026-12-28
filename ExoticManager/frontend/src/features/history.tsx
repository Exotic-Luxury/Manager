import { ChevronRight } from '@gravity-ui/icons'
import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { api, businessApi, type Module, type Page } from '../shared/api'
import type { components } from '../shared/generated'
import { DetailDialog, Empty, ErrorMessage, Loading, Pager } from '../shared/ui'

type Audit = components['schemas']['Audit']

const actionLabels: Record<string, string> = {
  created: 'Creación', updated: 'Actualización', deleted: 'Eliminación',
  archived: 'Archivo', posted: 'Contabilización', reversed: 'Reversión',
  issued: 'Emisión', cancelled: 'Cancelación', message_added: 'Mensaje añadido',
  custom_fields_updated: 'Campos personalizados actualizados',
}

function actionLabel(action: string) {
  return actionLabels[action] ?? action.replaceAll('_', ' ')
}

function formatDate(value: string) {
  return new Date(value).toLocaleString('es-CO', { timeZone: 'America/Bogota' })
}

function actorName(row: Audit) {
  return row.actor_name || row.legacy_actor || '—'
}

export function History({ business, modules }: { business: string; modules: Module[] }) {
  const [page, setPage] = useState(1)
  const [selected, setSelected] = useState<Audit>()
  const query = useQuery({
    queryKey: ['business', business, 'audit', page],
    queryFn: () => api<Page<Audit>>(businessApi(business, `audit/?page=${page}`)),
  })
  const resourceLabel = (row: Audit) => modules.find(module => module.code === row.resource)?.label ?? row.resource

  return <>
    <div className="page-heading"><h1>Historial</h1></div>
    <div className="panel">
      {query.isPending ? <Loading/> : query.isError ? <ErrorMessage error={query.error}/> : <>
        {query.data.results.length ? <div className="table-scroll history-table" tabIndex={0} role="region" aria-label="Historial de movimientos">
          <table>
            <thead><tr><th>Fecha</th><th>Usuario</th><th>Recurso</th><th>Operación</th><th>Detalle</th></tr></thead>
            <tbody>{query.data.results.map(row => <tr key={row.id}>
              <td className="tabular-nums">{formatDate(row.created_at)}</td>
              <td>{actorName(row)}</td>
              <td>{resourceLabel(row)}</td>
              <td>{actionLabel(row.action)}</td>
              <td><button type="button" className="button plain history-detail-button" aria-haspopup="dialog" onClick={() => setSelected(row)}>
                Ver detalle <ChevronRight aria-hidden="true"/>
              </button></td>
            </tr>)}</tbody>
          </table>
        </div> : <Empty>Sin movimientos de auditoría</Empty>}
        <Pager data={query.data} page={page} setPage={setPage}/>
      </>}
    </div>
    {selected && <HistoryDetail row={selected} resource={resourceLabel(selected)} onClose={() => setSelected(undefined)}/>}
  </>
}

function HistoryDetail({ row, resource, onClose }: { row: Audit; resource: string; onClose: () => void }) {
  return <DetailDialog title="Detalle del cambio" subtitle={`${resource} · ${actionLabel(row.action)}`} onClose={onClose}>
      <dl className="history-metadata">
        <div><dt>Fecha</dt><dd className="tabular-nums">{formatDate(row.created_at)}</dd></div>
        <div><dt>Usuario</dt><dd>{actorName(row)}</dd></div>
        <div className="history-object-id"><dt>Identificador del registro</dt><dd className="mono">{row.object_id}</dd></div>
      </dl>
      <div className="history-comparison">
        <AuditSnapshot title="Antes" value={row.before} empty="Sin datos anteriores"/>
        <AuditSnapshot title="Después" value={row.after} empty="Sin datos posteriores"/>
      </div>
  </DetailDialog>
}

function AuditSnapshot({ title, value, empty }: { title: string; value: unknown; empty: string }) {
  return <section className="history-snapshot">
    <h3>{title}</h3>
    {value == null ? <p className="history-snapshot-empty muted">{empty}</p> :
      <pre className="history-json" tabIndex={0} role="region" aria-label={`Datos ${title.toLowerCase()}`}>{JSON.stringify(value, null, 2)}</pre>}
  </section>
}
