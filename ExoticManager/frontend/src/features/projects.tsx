import { ChevronLeft, Plus } from '@gravity-ui/icons'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { api, businessApi, businessPath, formatDecimal, type Module, type Page } from '../shared/api'
import type { components } from '../shared/generated'
import { DetailDialog, Empty, ErrorMessage, Loading, Pager } from '../shared/ui'
import { CustomValues } from './custom-fields'
import { CatalogPanel, catalogSpecs } from './catalogs'

type Schema = components['schemas']
type Budget = Schema['ProjectBudget']
const today = () => new Date().toLocaleDateString('sv-SE', { timeZone: 'America/Bogota' })
const monthStart = () => today().slice(0, 7) + '-01'
const money = formatDecimal

export function ProjectsWorkspace({ business, module, record }: { business: string; module: Module; record?: string }) {
  const [params] = useSearchParams()
  if (record && record !== 'new' && params.get('edit') !== '1') return <ProjectDetail business={business} module={module} id={record} />
  return <>{!record && <div className="page-heading"><div><p className="section-label">General</p><h1>Proyectos</h1></div></div>}
    <CatalogPanel business={business} module={module} spec={catalogSpecs.projects} record={record} /></>
}

function ProjectDetail({ business, module, id }: { business: string; module: Module; id: string }) {
  const [start, setStart] = useState(monthStart()), [end, setEnd] = useState(today())
  const [period, setPeriod] = useState({ start: monthStart(), end: today() })
  const [page, setPage] = useState(1), [selected, setSelected] = useState<Budget | null | undefined>()
  const [error, setError] = useState<unknown>()
  const client = useQueryClient()
  const project = useQuery({queryKey:['business',business,'projects','detail',id],queryFn:()=>api<Schema['Project']>(businessApi(business,'projects/'+id+'/'))})
  const performance = useQuery({queryKey:['business',business,'projects',id,'performance',period],queryFn:()=>api<Schema['ProjectPerformanceOutput']>(businessApi(business,'projects/'+id+'/performance/?'+new URLSearchParams({date_from:period.start,date_to:period.end})))})
  const budgets=useQuery({queryKey:['business',business,'project_budgets',id,page],queryFn:()=>api<Page<Budget>>(businessApi(business,'project_budgets/?'+new URLSearchParams({project_id:id,page:String(page)})))})
  const refresh=async()=>{setSelected(undefined);await client.invalidateQueries({queryKey:['business',business]})}
  const remove=async(row:Budget)=>{if(!window.confirm('¿Eliminar este presupuesto?'))return;try{await api(businessApi(business,'project_budgets/'+row.id+'/'),{method:'DELETE',headers:{'If-Match':`"${row.version}"`}});await refresh()}catch(failure){setError(failure)}}
  return <><Link className="back-link" to={businessPath(business,'projects')}><ChevronLeft/> Proyectos</Link>
    <div className="page-heading"><div><h1>{project.data?.name??'Proyecto'}</h1>{project.data?.description&&<p className="muted">{project.data.description}</p>}</div>{module.can_edit&&<Link className="button secondary" to={businessPath(business,'projects/'+id)+'?edit=1'}>Editar proyecto</Link>}</div>
    {project.isError&&<ErrorMessage error={project.error}/>}
    <section className="panel form-panel project-panel" aria-labelledby="project-performance"><h2 id="project-performance">Rentabilidad</h2>
      <form className="table-toolbar" onSubmit={event=>{event.preventDefault();setPeriod({start,end})}}>
        <label className="field"><span>Desde</span><input type="date" required value={start} onChange={event=>setStart(event.target.value)}/></label>
        <label className="field"><span>Hasta</span><input type="date" required min={start} value={end} onChange={event=>setEnd(event.target.value)}/></label><button className="button secondary">Consultar</button>
      </form>
      {performance.isPending?<Loading/>:performance.isError?<ErrorMessage error={performance.error}/>:<>
        <div className="totals-strip"><div><span>Ingresos</span><strong>{money(performance.data.income_base)} {performance.data.currency_code}</strong></div><div><span>Gastos</span><strong>{money(performance.data.expenses_base)} {performance.data.currency_code}</strong></div><div><span>Resultado</span><strong>{money(performance.data.net_income_base)} {performance.data.currency_code}</strong></div></div>
        {performance.data.budget&&<div className="totals-strip"><div><span>Ingresos presupuestados</span><strong>{money(performance.data.budget.planned_income_base)}</strong><span>Diferencia {money(performance.data.income_variance_base??'0')}</span></div><div><span>Gastos presupuestados</span><strong>{money(performance.data.budget.planned_expenses_base)}</strong><span>Ahorro {money(performance.data.expense_variance_base??'0')}</span></div><div><span>Resultado vs presupuesto</span><strong>{money(performance.data.net_variance_base??'0')}</strong></div></div>}
        <div className="table-scroll" tabIndex={0} role="region" aria-label="Rentabilidad por cuenta"><table><thead><tr><th>Cuenta</th><th>Naturaleza</th><th className="numeric">Importe base</th></tr></thead><tbody>{performance.data.accounts.map(row=><tr key={row.account_id}><td>{row.code} · {row.name}</td><td>{row.kind==='income'?'Ingreso':'Gasto'}</td><td className="numeric">{money(row.amount_base)}</td></tr>)}</tbody></table></div>
        {!performance.data.accounts.length&&<Empty>El proyecto no tiene movimientos contabilizados para estas fechas.</Empty>}
      </>}
    </section>
    <section className="panel form-panel project-panel mt-5" aria-labelledby="project-budgets"><div className="document-section-heading"><h2 id="project-budgets">Presupuestos</h2>{module.can_edit&&<button className="button secondary" aria-haspopup="dialog" onClick={()=>setSelected(null)}><Plus/> Nuevo presupuesto</button>}</div>
      {error!=null&&<ErrorMessage error={error}/>}
      {selected!==undefined&&<DetailDialog title={selected?'Editar presupuesto':'Nuevo presupuesto'} onClose={()=>setSelected(undefined)}><BudgetForm business={business} id={id} budget={selected} start={period.start} end={period.end} onCancel={()=>setSelected(undefined)} onSave={refresh}/></DetailDialog>}
      {budgets.isPending?<Loading/>:budgets.isError?<ErrorMessage error={budgets.error}/>:<>
        <div className="table-scroll" tabIndex={0} role="region" aria-label="Presupuestos registrados"><table><thead><tr><th>Desde</th><th>Hasta</th><th>Descripción</th><th className="numeric">Ingresos base</th><th className="numeric">Gastos base</th><th>Acciones</th></tr></thead><tbody>{budgets.data.results.map(row=><tr key={row.id}><td>{row.start_date}</td><td>{row.end_date}</td><td>{row.description||'—'}</td><td className="numeric">{money(row.planned_income_base)}</td><td className="numeric">{money(row.planned_expenses_base)}</td><td><button className="button plain" onClick={()=>{setStart(row.start_date);setEnd(row.end_date);setPeriod({start:row.start_date,end:row.end_date})}}>Consultar</button>{module.can_edit&&<><button className="button plain" aria-haspopup="dialog" onClick={()=>setSelected(row)}>Editar</button><button className="button plain" onClick={()=>void remove(row)}>Eliminar</button></>}</td></tr>)}</tbody></table></div>
        {!budgets.data.results.length&&<Empty>No hay presupuestos registrados.</Empty>}
        <Pager data={budgets.data} page={page} setPage={setPage}/>
      </>}
    </section>
    <CustomValues business={business} resource="projects" record={id} writable={module.can_edit}/>
  </>
}

function BudgetForm({business,id,budget,start,end,onCancel,onSave}:{business:string;id:string;budget:Budget|null;start:string;end:string;onCancel:()=>void;onSave:()=>Promise<void>}){
  const [from,setFrom]=useState(budget?.start_date??start),[to,setTo]=useState(budget?.end_date??end)
  const [income,setIncome]=useState(budget?.planned_income_base??'0'),[expense,setExpense]=useState(budget?.planned_expenses_base??'0')
  const [description,setDescription]=useState(budget?.description??''),[busy,setBusy]=useState(false),[error,setError]=useState<unknown>()
  async function submit(event:FormEvent){event.preventDefault();setBusy(true);setError(undefined);try{
    await api(businessApi(business,'project_budgets/'+(budget?budget.id+'/':'')),{method:budget?'PATCH':'POST',headers:budget?{'If-Match':`"${budget.version}"`}:{},body:JSON.stringify({project_id:id,start_date:from,end_date:to,planned_income_base:income,planned_expenses_base:expense,description})})
    await onSave()
  }catch(failure){setError(failure)}finally{setBusy(false)}}
  return <form className="note-credit-form" onSubmit={submit}>{error!=null&&<ErrorMessage error={error}/>}<div className="form-grid">
    <label className="field"><span>Inicio presupuesto</span><input type="date" value={from} required onChange={event=>setFrom(event.target.value)}/></label>
    <label className="field"><span>Fin presupuesto</span><input type="date" value={to} min={from} required onChange={event=>setTo(event.target.value)}/></label>
    <label className="field"><span>Ingresos previstos base</span><input inputMode="decimal" value={income} required onChange={event=>setIncome(event.target.value)}/></label>
    <label className="field"><span>Gastos previstos base</span><input inputMode="decimal" value={expense} required onChange={event=>setExpense(event.target.value)}/></label>
    <label className="field"><span>Descripción presupuesto</span><input value={description} maxLength={255} onChange={event=>setDescription(event.target.value)}/></label>
    </div><div className="flex gap-2 mt-4"><button className="button primary" disabled={busy}>Guardar presupuesto</button><button className="button plain" type="button" onClick={onCancel}>Cancelar</button></div></form>
}
