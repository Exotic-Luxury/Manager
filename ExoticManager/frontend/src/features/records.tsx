import { Magnifier, Plus, ChevronLeft, Pencil, TrashBin } from '@gravity-ui/icons'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { api, businessApi, businessPath, fieldLabels, identifiers, type Customer,
  type CustomerInput, type Module, type Page, type ReferenceRow } from '../shared/api'
import { Empty, ErrorMessage, Loading, Pager } from '../shared/ui'
import { RelationControl } from './catalogs'
import { AttachmentPanel } from './attachments'
import { CustomValues } from './custom-fields'

export function RecordList({ business, module }: { business: string; module: Module }) {
  const [params, setParams] = useSearchParams()
  const field = identifiers[module.code]
  const filter = params.get(field) ?? ''
  const page = Number(params.get('page') ?? 1) || 1
  const [value, setValue] = useState(filter)
  const query = new URLSearchParams({ page: String(page) })
  if (filter !== '') query.set(field, filter)
  const records = useQuery({
    queryKey: ['business', business, module.code, 'list', filter, page],
    queryFn: () => api<Page<ReferenceRow & Partial<Customer>>>(businessApi(business, `${module.code}/?${query}`)),
  })
  const filterRecords = (event: FormEvent) => {
    event.preventDefault()
    setParams(value !== '' ? { [field]: value } : {})
  }
  return <>
    <div className="page-heading">
      <div><p className="section-label">{module.group}</p><h1>{module.label}</h1><p className="muted">{module.can_edit ? 'Gestiona los registros de esta empresa.' : 'Consulta de identificadores y registros de referencia.'}</p></div>
      {module.can_edit && <Link className="button primary" to={businessPath(business, `${module.code}/new`)}><Plus /> Nuevo cliente</Link>}
    </div>
    <div className="panel">
      <form className="table-toolbar" onSubmit={filterRecords}>
        <label className="field search-field"><span>{fieldLabels[field]} exacto</span><div className="input-icon"><Magnifier /><input value={value} onChange={e => setValue(e.target.value)} placeholder={fieldLabels[field]} maxLength={255} /></div></label>
        <button className="button secondary" type="submit">Buscar</button>
        {filter !== '' && <button className="button plain" type="button" onClick={() => { setValue(''); setParams({}) }}>Limpiar</button>}
      </form>
      {records.isPending ? <Loading /> : records.isError ? <ErrorMessage error={records.error} /> : <>
        <div className="table-scroll" tabIndex={0} role="region" aria-label={module.label}>
          <table><thead><tr><th>{fieldLabels[field]}</th><th>{field === 'reference' ? 'Descripción' : 'Nombre'}</th>{module.code === 'customers' && <><th>Correo</th><th>Estado</th></>}<th><span className="sr-only">Acción</span></th></tr></thead>
            <tbody>{records.data.results.map(row => <tr key={row.id}>
              <td className="mono">{row[field as 'code' | 'item_code' | 'reference'] || '—'}</td>
              <td><Link className="record-link" to={businessPath(business, `${module.code}/${row.id}`)}>{row.name || row.description || 'Ver registro'}</Link></td>
              {module.code === 'customers' && <><td>{row.email || '—'}</td><td><span className={row.is_active ? 'status-tag active' : 'status-tag'}>{row.is_active ? 'Activo' : 'Inactivo'}</span></td></>}
              <td><Link className="icon-button" aria-label={`Abrir ${row.name || row.id}`} to={businessPath(business, `${module.code}/${row.id}`)}>{module.can_edit ? <Pencil /> : <ChevronLeft className="rotate-180" />}</Link></td>
            </tr>)}</tbody>
          </table>
        </div>
        {!records.data.results.length && <Empty>{filter ? 'No se encontraron coincidencias exactas.' : 'Todavía no hay registros.'}</Empty>}
        <Pager data={records.data} page={page} setPage={next => setParams({ ...(filter ? { [field]: filter } : {}), page: String(next) })} />
      </>}
    </div>
  </>
}

function CustomerForm({ business, module, customer }: { business: string; module: Module; customer?: Customer }) {
  const [form, setForm] = useState<CustomerInput>({
    name: customer?.name ?? '', code: customer?.code ?? '', email: customer?.email ?? '',
    phone: customer?.phone ?? '', billing_address: customer?.billing_address ?? '', is_active: customer?.is_active ?? true,
    currency_id: customer?.currency_id ?? null, control_account_id: customer?.control_account_id ?? null, division_id: customer?.division_id ?? null, tax_identifier: customer?.tax_identifier ?? '', payment_terms_days: customer?.payment_terms_days ?? 0,
  })
  const [error, setError] = useState<unknown>()
  const [saving, setSaving] = useState(false)
  const [idempotencyKey] = useState(() => crypto.randomUUID())
  const [editingVersion] = useState(customer?.version)
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const list = businessPath(business, 'customers')
  const setField = (key: keyof CustomerInput, value: string | boolean | number | null) => setForm(state => ({ ...state, [key]: value }))
  async function submit(event: FormEvent) {
    event.preventDefault()
    setSaving(true); setError(undefined)
    try {
      await api<Customer>(businessApi(business, `customers/${customer ? customer.id + '/' : ''}`), {
        method: customer ? 'PATCH' : 'POST',
        headers: customer ? { 'If-Match': `"${editingVersion}"` } : { 'Idempotency-Key': idempotencyKey },
        body: JSON.stringify(form),
      })
      await queryClient.invalidateQueries({ queryKey: ['business', business] })
      navigate(list)
    } catch (err) { setError(err) } finally { setSaving(false) }
  }
  async function remove() {
    if (!customer || !window.confirm('¿Eliminar este cliente?')) return
    setSaving(true); setError(undefined)
    try {
      await api(businessApi(business, `customers/${customer.id}/`), { method: 'DELETE', headers: { 'If-Match': `"${editingVersion}"` } })
      await queryClient.invalidateQueries({ queryKey: ['business', business] })
      navigate(list)
    } catch (err) { setError(err) } finally { setSaving(false) }
  }
  return <>
    <Link className="back-link" to={list}><ChevronLeft /> Clientes</Link>
    <div className="page-heading"><div><h1>{customer ? customer.name : 'Nuevo cliente'}</h1><p className="muted">Datos de identificación y contacto.</p></div></div>
    <form className="panel form-panel" onSubmit={submit}>
      {error !== undefined && <ErrorMessage error={error} />}
      <fieldset disabled={!module.can_edit || saving}>
        <div className="form-grid">
          <label className="field"><span>Nombre *</span><input required maxLength={255} value={form.name} onChange={e => setField('name', e.target.value)} /></label>
          <label className="field"><span>Código</span><input maxLength={255} value={form.code} onChange={e => setField('code', e.target.value)} /></label>
          <label className="field"><span>Correo electrónico</span><input type="email" value={form.email} onChange={e => setField('email', e.target.value)} /></label>
          <label className="field"><span>Teléfono</span><input maxLength={64} value={form.phone} onChange={e => setField('phone', e.target.value)} /></label>
          <label className="field span-full"><span>Dirección de facturación</span><textarea rows={3} value={form.billing_address} onChange={e => setField('billing_address', e.target.value)} /></label>
          <label className="field"><span>Identificación fiscal</span><input value={form.tax_identifier??''} maxLength={80} onChange={e=>setField('tax_identifier',e.target.value)}/></label>
          <label className="field"><span>Plazo de pago (días)</span><input type="number" min={0} value={form.payment_terms_days??0} onChange={e=>setField('payment_terms_days',Number(e.target.value))}/></label>
          <RelationControl business={business} endpoint="currencies" label="Moneda" value={form.currency_id??''} onChange={v=>setField('currency_id',v||null)}/>
          <RelationControl business={business} endpoint="ledger/accounts" label="Cuenta por cobrar" filter={r=>r.role==='receivable'} value={form.control_account_id??''} onChange={v=>setField('control_account_id',v||null)}/>
          <RelationControl business={business} endpoint="divisions" label="División" value={form.division_id??''} onChange={v=>setField('division_id',v||null)}/>
          <label className="checkbox-line"><input type="checkbox" checked={form.is_active} onChange={e => setField('is_active', e.target.checked)} /> Cliente activo</label>
        </div>
      </fieldset>
      {module.can_edit && <div className="form-actions">
        {customer && <button type="button" disabled={saving} className="button danger" onClick={remove}><TrashBin /> Eliminar</button>}
        <div className="flex gap-2 ml-auto"><Link className="button secondary" to={list}>Cancelar</Link><button disabled={saving} className="button primary" type="submit">{saving ? 'Guardando…' : 'Guardar cliente'}</button></div>
      </div>}
    </form>
    {customer&&<CustomValues business={business} resource="customers" record={customer.id} writable={module.can_edit}/>}
  </>
}

export function RecordDetail({ business, module, modules=[], record }: { business: string; module: Module; modules?: Module[]; record: string }) {
  const isNew = record === 'new'
  const info = useQuery({
    queryKey: ['business', business, module.code, 'detail', record],
    queryFn: () => api<Customer & ReferenceRow>(businessApi(business, `${module.code}/${record}/`)),
    enabled: !isNew,
  })
  if (isNew) return module.code === 'customers' && module.can_edit
    ? <CustomerForm business={business} module={module} /> : <Empty>Operación no disponible.</Empty>
  if (info.isPending) return <Loading />
  if (info.isError) return <ErrorMessage error={info.error} />
  if (module.code === 'customers') return <><CustomerForm key={info.data.id} business={business} module={module} customer={info.data} /><AttachmentPanel business={business} modules={modules} document={{resource:module.code,id:info.data.id,canEdit:module.can_edit}}/></>
  const field = identifiers[module.code] as 'reference' | 'code' | 'item_code'
  return <><Link className="back-link" to={businessPath(business, module.code)}><ChevronLeft /> {module.label}</Link>
    <div className="page-heading"><div><h1>{info.data.name || info.data.description || info.data[field]}</h1></div></div>
    <div className="panel form-panel"><dl className="details"><dt>{fieldLabels[field]}</dt><dd>{info.data[field] || '—'}</dd>
      <dt>Identificador</dt><dd className="mono break-all">{info.data.id}</dd></dl></div></>
}
