import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { api, businessApi, businessPath, formatDecimal, type Page } from '../shared/api'
import type { components } from '../shared/generated'
import { DetailDialog, Empty, ErrorMessage, Loading, Pager } from '../shared/ui'
import { RelationControl } from './catalogs'

type Schema = components['schemas']
type Adjustment = Schema['InventoryAdjustmentOutput']
const today = () => new Date().toLocaleDateString('sv-SE', { timeZone: 'America/Bogota' })

export function ManualValuation({ business, item, canEdit, canReadLedger }: {
  business: string; item: Schema['InventoryItem']; canEdit: boolean; canReadLedger: boolean
}) {
  const [costPage, setCostPage] = useState(1), [adjustPage, setAdjustPage] = useState(1)
  const [mode, setMode] = useState<'cost' | 'adjust' | 'reverse' | null>(null)
  const [selected, setSelected] = useState<string>(), [day, setDay] = useState(today())
  const [value, setValue] = useState(''), [account, setAccount] = useState(item.cost_account_id ?? '')
  const [reason, setReason] = useState(''), [error, setError] = useState<unknown>(), [busy, setBusy] = useState(false)
  const endpoint = 'inventory_items/' + item.id + '/'
  const client = useQueryClient()
  const costs = useQuery({ queryKey: ['business', business, 'inventory_items', item.id, 'unit_costs', costPage],
    queryFn: () => api<Page<Schema['UnitCostOutput']>>(businessApi(business, endpoint + 'unit_costs/?page=' + costPage)) })
  const adjustments = useQuery({ queryKey: ['business', business, 'inventory_items', item.id, 'adjustments', adjustPage],
    queryFn: () => api<Page<Adjustment>>(businessApi(business, endpoint + 'adjustments/?page=' + adjustPage)) })
  const start = (next: typeof mode, adjustment?: string) => {
    setMode(next); setSelected(adjustment); setDay(today()); setValue(''); setReason(''); setAccount(item.cost_account_id ?? ''); setError(undefined)
  }
  const submit = async (event: FormEvent) => {
    event.preventDefault()
    const action = mode === 'cost' ? 'unit_costs/' : mode === 'adjust' ? 'adjustments/' : 'adjustments/' + selected + '/reverse/'
    const data = mode === 'cost' ? { effective_date: day, unit_cost_base: value } : mode === 'adjust'
      ? { effective_date: day, target_value_base: value, expense_account_id: account, reason } : { effective_date: day, reason }
    setBusy(true); setError(undefined)
    try {
      await api(businessApi(business, endpoint + action), { method: 'POST', body: JSON.stringify(data) })
      start(null); setCostPage(1); setAdjustPage(1)
      await client.invalidateQueries({ queryKey: ['business', business] })
    } catch (failure) { setError(failure) } finally { setBusy(false) }
  }
  const ledgerLink = (id: string) => businessPath(business, 'ledger/' + id) + '?tab=postings'
  return <section className="panel form-panel mb-5" aria-labelledby="manual-valuation-title">
    <div className="document-section-heading">
      <div><h2 id="manual-valuation-title">Costo manual y ajustes</h2><p className="muted">El costo vigente se aplica a cada salida desde su fecha. Los ajustes contabilizan diferencias de valor sin cambiar las unidades propias.</p></div>
      {canEdit && <div className="flex flex-wrap gap-2"><button className="button secondary" aria-haspopup="dialog" onClick={() => start('cost')}>Registrar costo unitario</button>
        {(canReadLedger || item.cost_account_id) && <button className="button secondary" aria-haspopup="dialog" onClick={() => start('adjust')}>Ajustar valor contable</button>}</div>}
    </div>
    {mode && <DetailDialog title={mode === 'cost' ? 'Nuevo costo unitario' : mode === 'adjust' ? 'Ajuste de valor contable' : 'Reversión del ajuste'} onClose={()=>start(null)}><form onSubmit={submit}>
      {error != null && <ErrorMessage error={error} />}
      <fieldset disabled={busy} className="form-grid">
        <label className="field"><span>Fecha efectiva</span><input type="date" required value={day} onChange={event => setDay(event.target.value)} /></label>
        {mode !== 'reverse' && <label className="field"><span>{mode === 'cost' ? 'Costo unitario base' : 'Nuevo valor contable base'}</span><input inputMode="decimal" required pattern="[0-9]+([.][0-9]+)?" value={value} onChange={event=>setValue(event.target.value)} /></label>}
        {mode === 'adjust' && canReadLedger && <RelationControl business={business} endpoint="ledger/accounts" label="Cuenta de ajuste" value={account} onChange={setAccount} required filter={row=>row.group_kind==='expense'&&row.role==='general'&&row.is_active===true} />}
        {mode !== 'cost' && <label className="field"><span>Motivo</span><input required maxLength={255} value={reason} onChange={event=>setReason(event.target.value)} /></label>}
      </fieldset>
      <div className="flex flex-wrap gap-2 mt-3"><button className="button primary" disabled={busy}>{mode==='cost'?'Guardar costo':mode==='adjust'?'Contabilizar ajuste':'Confirmar reversión'}</button>
        <button type="button" className="button plain" disabled={busy} onClick={()=>start(null)}>Cancelar</button></div>
    </form></DetailDialog>}
    <div className="mt-4"><h3>Costos unitarios registrados</h3>
      {costs.isPending ? <Loading/> : costs.isError ? <ErrorMessage error={costs.error}/> : <>
        {costs.data.results.length ? <div className="table-scroll" tabIndex={0} role="region" aria-label="Costos unitarios"><table><thead><tr><th>Vigente desde</th><th className="numeric">Costo en moneda base</th></tr></thead><tbody>{costs.data.results.map(cost=><tr key={cost.id}><td>{cost.effective_date}</td><td className="numeric">{formatDecimal(cost.unit_cost_base)}</td></tr>)}</tbody></table></div> : <Empty>Registra el primer costo antes de contabilizar una salida.</Empty>}
        <Pager data={costs.data} page={costPage} setPage={setCostPage}/></>}
    </div>
    <div className="mt-4"><h3>Ajustes de valoración</h3>
      {adjustments.isPending ? <Loading/> : adjustments.isError ? <ErrorMessage error={adjustments.error}/> : <>
        {adjustments.data.results.length ? <div className="table-scroll" tabIndex={0} role="region" aria-label="Ajustes de valoración"><table><thead><tr><th>Fecha</th><th>Motivo</th><th className="numeric">Valor anterior</th><th className="numeric">Nuevo valor</th><th>Estado</th><th>Asiento</th><th>Acciones</th></tr></thead><tbody>{adjustments.data.results.map(row=><tr key={row.id}>
          <td>{row.effective_date}</td><td>{row.reason}</td><td className="numeric">{formatDecimal(row.previous_value_base)}</td><td className="numeric">{formatDecimal(row.target_value_base)}</td><td><span className={row.reversal_date?'status-tag':'status-tag active'}>{row.reversal_date?'Revertido':'Confirmado'}</span>{row.reversal_date&&<div className="muted small">{row.reversal_date}</div>}</td>
          <td>{row.posting_id&&<Link className="record-link" to={ledgerLink(row.posting_id)}>Ver ajuste</Link>}{row.reversal_posting_id&&<div><Link className="record-link" to={ledgerLink(row.reversal_posting_id)}>Ver reversión</Link></div>}</td>
          <td>{canEdit&&!row.reversal_date&&<button className="button plain" aria-haspopup="dialog" onClick={()=>start('reverse',row.id)}>Revertir</button>}</td></tr>)}</tbody></table></div> : <Empty>No hay ajustes contabilizados.</Empty>}
        <Pager data={adjustments.data} page={adjustPage} setPage={setAdjustPage}/></>}
    </div>
  </section>
}
