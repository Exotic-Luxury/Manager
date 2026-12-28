import { Magnifier, ChevronRight } from '@gravity-ui/icons'
import { useQuery } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { api, businessApi, businessPath, fieldLabels, type Module, type Page, type SearchResult } from '../shared/api'
import { Empty, ErrorMessage, Loading, Pager } from '../shared/ui'

export function SearchPage({ business, modules }: { business: string; modules: Module[] }) {
  const [params, setParams] = useSearchParams()
  const query = params.get('q') ?? ''
  const selected = params.get('field') ?? 'q'
  const page = Number(params.get('page') ?? 1) || 1
  const [value, setValue] = useState(query)
  const [field, setField] = useState(selected)
  const results = useQuery({
    queryKey: ['business', business, 'search', query, selected, page],
    queryFn: () => api<Page<SearchResult>>(businessApi(business, `search/?${new URLSearchParams({ [selected]: query, page: String(page) })}`)),
    enabled: query !== '',
  })
  function submit(event: FormEvent) {
    event.preventDefault()
    if (value.trim()) setParams({ q: value, field })
  }
  return <>
    <div className="page-heading"><div><p className="section-label">Búsqueda</p><h1>Buscar registros</h1><p className="muted">Encuentra coincidencias exactas por código o referencia.</p></div></div>
    <div className="panel">
      <form className="table-toolbar" onSubmit={submit}>
        <label className="field search-field"><span>Identificador</span><div className="input-icon"><Magnifier /><input value={value} required maxLength={255} onChange={event => setValue(event.target.value)} /></div></label>
        <label className="field"><span>Campo</span><select value={field} onChange={event => setField(event.target.value)}>
          <option value="q">Todos los identificadores</option><option value="code">Código</option><option value="item_code">Código de artículo</option><option value="reference">Referencia</option>
        </select></label>
        <button type="submit" className="button primary">Buscar</button>
      </form>
      {query === '' ? <Empty>Escribe un código o referencia para comenzar.</Empty> : results.isPending ? <Loading /> : results.isError ? <ErrorMessage error={results.error} /> : <>
        <div className="table-scroll" tabIndex={0} role="region" aria-label="Resultados de búsqueda"><table><thead><tr><th>Módulo</th><th>Identificador</th><th>Registro</th><th><span className="sr-only">Ir al registro</span></th></tr></thead>
          <tbody>{results.data.results.map(row => <tr key={row.resource + row.id}><td>{modules.find(m => m.code === row.resource)?.label ?? row.resource}</td>
            <td><span className="mono">{row.matched_value}</span><div className="small muted">{fieldLabels[row.matched_field]}</div></td>
            <td><Link className="record-link" to={businessPath(business, `${row.resource}/${row.id}`)}>{row.label || row.matched_value}</Link></td>
            <td><Link className="icon-button" aria-label="Abrir registro" to={businessPath(business, `${row.resource}/${row.id}`)}><ChevronRight /></Link></td></tr>)}</tbody></table></div>
        {!results.data.results.length && <Empty>No se encontraron coincidencias exactas.</Empty>}
        <Pager data={results.data} page={page} setPage={next => setParams({ q: query, field: selected, page: String(next) })} />
      </>}
    </div>
  </>
}
