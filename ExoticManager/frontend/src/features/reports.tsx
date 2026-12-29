import { ArrowDownToLine, FloppyDisk, Printer, TrashBin } from '@gravity-ui/icons'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type ReactNode } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { api, businessApi, businessPath, formatAmount, formatDate, formatDecimal, type Module, type Page } from '../shared/api'
import type { components } from '../shared/generated'
import { Empty, ErrorMessage, Loading, Pager } from '../shared/ui'
import { RelationControl, display } from './catalogs'

type Schema=components['schemas']
type ReportKind='trial_balance'|'balance_sheet'|'profit_and_loss'|'general_ledger'|'portfolio'|'bank_balances'
type ReportData=Schema['TrialReport']|Schema['BalanceReport']|Schema['ProfitReport']|Schema['LedgerReport']|Schema['PortfolioReport']|Schema['BankBalanceReport']
type Saved=Schema['SavedReport']
type Filters=Record<string,string>
const titles:Record<ReportKind,string>={trial_balance:'Balance de comprobación',balance_sheet:'Balance general',
  profit_and_loss:'Estado de resultados',general_ledger:'Libro mayor',portfolio:'Cartera',bank_balances:'Bancos y caja'}
const today=()=>new Date().toLocaleDateString('sv-SE',{timeZone:'America/Bogota'})
const yearStart=(day:string)=>day.slice(0,4)+'-01-01'
const numeric=(value:string|null|undefined)=>value==null?'—':formatDecimal(value)
const labels:Record<string,string>={assets:'Activo',liabilities:'Pasivo',equity_accounts:'Patrimonio registrado',
  accumulated_result:'Resultado acumulado',equity:'Patrimonio total',liabilities_and_equity:'Pasivo + patrimonio',
  difference:'Diferencia',income:'Ingresos',expenses:'Gastos',net_income:'Resultado',
  current:'Al corriente',days_1_30:'1–30 días',days_31_60:'31–60 días',days_61_90:'61–90 días',days_over_90:'Más de 90 días'}
const dateInput=(caption:string,value:string,onChange:(v:string)=>void,required=false)=>
  <label className="field"><span>{caption}</span><input type="date" required={required} value={value} onChange={e=>onChange(e.target.value)}/></label>

function defaults(kind:ReportKind,params:URLSearchParams):Filters{
  const end=params.get('date_to')||today()
  const initial:Filters={date_to:end}
  if(!['balance_sheet','portfolio'].includes(kind))initial.date_from=params.get('date_from')??(kind==='profit_and_loss'?yearStart(end):'')
  for(const field of ['comparison_date_from','comparison_date_to','division_id','account_id','party_id','overdue_only'])
    if(params.has(field))initial[field]=params.get(field)??''
  if(kind==='portfolio')initial.side=params.get('side')||'receivable'
  return initial
}
function cleanFilters(filters:Filters):Filters{
  return Object.fromEntries(Object.entries(filters).filter(([,value])=>value!==''))
}
function reportPath(business:string,kind:ReportKind,filters:Filters={}){
  return businessPath(business,'reports')+'?'+new URLSearchParams({tab:kind,...cleanFilters(filters)})
}
function ledgerLink(business:string,id:string,filters:Filters){
  const {date_from='',date_to='',division_id=''}=filters
  return reportPath(business,'general_ledger',{account_id:id,date_from,date_to,division_id})
}
function ReportStats({items,currency}:{items:{label:string;value:string|null|undefined;emphasis?:boolean}[];currency:string}){
  return <div className="report-stats">{items.map(item=><div className={'report-stat '+(item.emphasis?'emphasis':'')} key={item.label}>
    <span>{item.label}</span><strong>{numeric(item.value)} <small>{item.value!=null?currency:''}</small></strong>
  </div>)}</div>
}
function ReportHeading({title,from,to,currency}:{title:string;from?:string|null;to:string;currency:string}){
  return <div className="report-paper-heading"><div><h2>{title}</h2><p className="muted">{from?from+' a ': 'Al '}{to}</p></div><span className="currency-chip">{currency}</span></div>
}
function AccountName({business,id,code,name,filters}:{business:string;id:string;code:string;name:string;filters:Filters}){
  return <Link className="record-link" to={ledgerLink(business,id,filters)}><span className="mono muted">{code}</span> · {name}</Link>
}

function Trial({business,data,filters}:{business:string;data:Schema['TrialReport'];filters:Filters}){
  return <>
    <ReportHeading title={titles.trial_balance} from={data.date_from} to={data.date_to} currency={data.currency_code}/>
    <ReportStats currency={data.currency_code} items={[{label:'Débitos del período',value:data.total_debit},{label:'Créditos del período',value:data.total_credit},{label:'Diferencia de cierre',value:data.closing_difference,emphasis:true}]}/>
    <div className="report-status"><span className={'status-tag '+(data.balanced?'active':'partial')}>{data.balanced?'Balanceado':'Diferencia en la selección'}</span></div>
    <div className="table-scroll" tabIndex={0} role="region" aria-label="Balance de comprobación"><table><thead><tr><th>Cuenta</th><th>Grupo</th><th>Naturaleza</th><th className="numeric">Saldo inicial</th><th className="numeric">Débito</th><th className="numeric">Crédito</th><th className="numeric">Saldo final</th></tr></thead><tbody>
      {data.accounts.map(row=><tr key={row.account_id}><td><AccountName business={business} id={row.account_id} code={row.account_code} name={row.account_name} filters={filters}/></td><td>{row.group_name}</td><td>{display(row.kind)}</td>
        <td className="numeric">{numeric(row.opening)}</td><td className="numeric">{numeric(row.debit)}</td><td className="numeric">{numeric(row.credit)}</td><td className="numeric font-semibold">{numeric(row.balance)}</td></tr>)}
    </tbody></table></div>
  </>
}

function Statement({business,data,filters,kind}:{business:string;data:Schema['BalanceReport']|Schema['ProfitReport'];filters:Filters;kind:ReportKind}){
  const comparison=data.comparison_totals!=null
  const values=data.totals as unknown as Record<string,string>
  const compare=data.comparison_totals as unknown as Record<string,string>|null
  const isBalance=kind==='balance_sheet'
  const mainFields=isBalance?['assets','liabilities','equity']:['income','expenses','net_income']
  const groups=isBalance?['asset','liability','equity']:['income','expense']
  return <>
    <ReportHeading title={titles[kind]} from={'date_from'in data?data.date_from:null} to={data.date_to} currency={data.currency_code}/>
    <ReportStats currency={data.currency_code} items={mainFields.map(key=>({label:labels[key],value:values[key],emphasis:key==='equity'||key==='net_income'}))}/>
    {isBalance&&<div className="report-status"><span className={'status-tag '+((data as Schema['BalanceReport']).balanced?'active':'partial')}>{(data as Schema['BalanceReport']).balanced?'Balanceado':'Diferencia en la selección'}</span></div>}
    <div className="table-scroll" tabIndex={0} role="region" aria-label="Saldos por cuenta"><table><thead><tr><th>Cuenta</th><th>Grupo</th><th className="numeric">{data.date_to}</th>{comparison&&<th className="numeric">{data.comparison_date_to}</th>}</tr></thead><tbody>
      {groups.map(group=><StatementGroup key={group} business={business} title={display(group)} rows={data.accounts.filter(a=>a.kind===group)} comparison={comparison} filters={filters}/>)}
      {Object.entries(values).map(([key,value])=><tr key={key} className="report-total-row"><td>{labels[key]??key}</td><td></td><td className="numeric">{numeric(value)}</td>{comparison&&<td className="numeric">{numeric(compare?.[key])}</td>}</tr>)}
    </tbody></table></div>
  </>
}
function StatementGroup({business,title,rows,comparison,filters}:{business:string;title:string;rows:Schema['StatementRow'][];comparison:boolean;filters:Filters}){
  return <><tr className="report-group-row"><td colSpan={comparison?4:3}>{title}</td></tr>{rows.map(row=><tr key={row.account_id}><td><AccountName business={business} id={row.account_id} code={row.account_code} name={row.account_name} filters={filters}/></td><td>{row.group_name}</td><td className="numeric">{numeric(row.amount)}</td>{comparison&&<td className="numeric">{numeric(row.comparison_amount)}</td>}</tr>)}</>
}

function Ledger({business,data}:{business:string;data:Schema['LedgerReport']}){
  return <>
    <ReportHeading title={data.account_code+' · '+data.account_name} from={data.date_from} to={data.date_to} currency={data.currency_code}/>
    <ReportStats currency={data.currency_code} items={[{label:'Saldo inicial',value:data.opening},{label:'Débitos',value:data.total_debit},{label:'Créditos',value:data.total_credit},{label:'Saldo final',value:data.closing,emphasis:true}]}/>
    <div className="table-scroll" tabIndex={0} role="region" aria-label="Movimientos del libro mayor"><table><thead><tr><th>Fecha</th><th>Referencia</th><th>Descripción</th><th className="numeric">Débito base</th><th className="numeric">Crédito base</th><th className="numeric">Saldo</th></tr></thead><tbody>
    {data.results.map(row=><tr key={row.id}><td>{row.effective_date}</td><td>{row.posting_id?<Link className="record-link" to={businessPath(business,'ledger/'+row.posting_id)+'?tab=postings'}>{row.reference}</Link>:row.reference}</td>
      <td>{row.description}</td><td className="numeric">{numeric(row.debit_base)}</td><td className="numeric">{numeric(row.credit_base)}</td><td className="numeric font-semibold">{numeric(row.balance)}</td></tr>)}
    </tbody></table></div>{!data.results.length&&<Empty>Sin movimientos en este período.</Empty>}
  </>
}
function Portfolio({business,data}:{business:string;data:Schema['PortfolioReport']}){
  return <>
    <ReportHeading title={data.side==='receivable'?'Cuentas por cobrar':'Cuentas por pagar'} to={data.date_to} currency={data.currency_code}/>
    <ReportStats currency={data.currency_code} items={[{label:'Facturas pendientes',value:data.outstanding_base},{label:'Anticipos y notas sin aplicar',value:data.advances_base},{label:'Cartera neta',value:data.net_base,emphasis:true}]}/>
    <div className="report-aging"><h3>Antigüedad del saldo</h3><div className="report-aging-grid">{Object.entries(data.aging).map(([key,value])=><div key={key}><span>{labels[key]}</span><strong>{numeric(value)}</strong></div>)}</div></div>
    {data.reconciled!==null&&<div className="report-reconcile"><span className={'status-tag '+(data.reconciled?'active':'partial')}>{data.reconciled?'Auxiliar conciliado':'Diferencia del auxiliar'}</span>
      <span>Cuenta de control <strong>{numeric(data.ledger_control_base)}</strong></span>
      <span>Otros movimientos contables <strong>{numeric(data.other_control_base)}</strong></span>
      <span>Diferencia <strong>{numeric(data.difference_base)}</strong></span></div>}
    <div className="table-scroll" tabIndex={0} role="region" aria-label="Cartera por documento"><table><thead><tr><th>Referencia</th><th>Tercero</th><th>Fecha</th><th>Vence</th><th className="numeric">Días vencidos</th><th className="numeric">Pendiente</th><th className="numeric">Pendiente base</th></tr></thead><tbody>
      {data.results.map(row=><tr key={row.id}><td>{row.document_id?<Link className="record-link" to={businessPath(business,row.resource+'/'+row.document_id)}>{row.reference}</Link>:row.reference}<div className="muted text-xs">{row.row_type==='advance'?'Anticipo':row.row_type==='note'?'Nota':'Factura'}</div></td>
        <td>{row.party_name}</td><td>{row.document_date}</td><td>{row.due_date??'—'}</td><td className="numeric">{row.days_overdue}</td>
        <td className="numeric">{numeric(row.outstanding)} {row.currency_code}</td><td className="numeric font-semibold">{numeric(row.outstanding_base)}</td></tr>)}
    </tbody></table></div>{!data.results.length&&<Empty>Sin facturas o anticipos pendientes al corte seleccionado.</Empty>}
  </>
}
function BankBalances({business,data}:{business:string;data:Schema['BankBalanceReport']}){
  return <>
    <ReportHeading title={titles.bank_balances} from={data.date_from} to={data.date_to} currency={data.currency_code}/>
    <ReportStats currency={data.currency_code} items={[{label:'Saldo inicial base',value:data.opening_base},{label:'Ingresos base',value:data.inflow_base},
      {label:'Egresos base',value:data.outflow_base},{label:'Saldo final base',value:data.closing_base,emphasis:true}]}/>
    <div className="table-scroll" tabIndex={0} role="region" aria-label="Saldos de bancos y caja"><table><thead><tr><th>Cuenta</th><th>Moneda</th><th className="numeric">Inicial</th><th className="numeric">Ingresos</th><th className="numeric">Egresos</th><th className="numeric">Final</th><th className="numeric">Final base</th></tr></thead><tbody>
    {data.accounts.map(row=><tr key={row.bank_account_id}><td><Link className="record-link" to={businessPath(business,'bank_and_cash_accounts/'+row.bank_account_id)+'?tab=statement'}>{row.code} · {row.name}</Link></td><td>{row.currency_code}</td>
      <td className="numeric">{numeric(row.opening)}</td><td className="numeric">{numeric(row.inflow)}</td><td className="numeric">{numeric(row.outflow)}</td><td className="numeric">{numeric(row.closing)}</td><td className="numeric font-semibold">{numeric(row.closing_base)}</td></tr>)}
    </tbody></table></div>{!data.accounts.length&&<Empty>No hay cuentas bancarias o de caja.</Empty>}
  </>
}

function ReportPanel({business,module,kind,params,setParams}:{business:string;module:Module;kind:ReportKind;params:URLSearchParams;setParams:(v:URLSearchParams)=>void}){
  const qc=useQueryClient()
  const [form,setForm]=useState(()=>defaults(kind,params))
  const [applied,setApplied]=useState(()=>cleanFilters(defaults(kind,params)))
  const [page,setPage]=useState(Number(params.get('page')??1)||1)
  const [saveName,setSaveName]=useState('')
  const [saveOpen,setSaveOpen]=useState(false)
  const [presetError,setPresetError]=useState<unknown>()
  const [saving,setSaving]=useState(false)
  const comparable=kind==='balance_sheet'||kind==='profit_and_loss'
  const paged=kind==='general_ledger'||kind==='portfolio'
  const ready=kind!=='general_ledger'||!!applied.account_id
  const saved=useQuery({queryKey:['business',business,'reports','saved'],queryFn:()=>api<Page<Saved>>(businessApi(business,'reports/saved/?page_size=100'))})
  const query=useQuery({queryKey:['business',business,'reports',kind,applied,page],enabled:ready,
    queryFn:()=>api<ReportData>(businessApi(business,'reports/'+kind+'/?'+new URLSearchParams({...applied,...(paged?{page:String(page)}:{})})))})
  const change=(field:string,value:string)=>setForm(previous=>({...previous,[field]:value}))
  function apply(filters:Filters){
    const cleaned=cleanFilters(filters)
    setApplied(cleaned);setPage(1);setParams(new URLSearchParams({tab:kind,...cleaned}))
  }
  async function save(){
    setSaving(true);setPresetError(undefined)
    try{
      await api(businessApi(business,'reports/saved/'),{method:'POST',body:JSON.stringify({name:saveName,report:kind,filters:applied})})
      await qc.invalidateQueries({queryKey:['business',business,'reports','saved']})
      setSaveName('');setSaveOpen(false)
    }catch(e){setPresetError(e)}finally{setSaving(false)}
  }
  async function remove(preset:Saved){
    if(!window.confirm('¿Eliminar este informe guardado?'))return
    try{
      await api(businessApi(business,'reports/saved/'+preset.id+'/'),{method:'DELETE',headers:{'If-Match':'"'+preset.version+'"'}})
      await qc.invalidateQueries({queryKey:['business',business,'reports','saved']})
    }catch(e){setPresetError(e)}
  }
  let content:ReactNode
  if(!ready)content=<Empty>Seleccione una cuenta para consultar el mayor.</Empty>
  else if(query.isPending)content=<Loading/>
  else if(query.isError)content=<ErrorMessage error={query.error}/>
  else{
    const data=query.data
    content=kind==='trial_balance'?<Trial business={business} data={data as Schema['TrialReport']} filters={applied}/>:
      kind==='balance_sheet'||kind==='profit_and_loss'?<Statement business={business} data={data as Schema['BalanceReport']|Schema['ProfitReport']} kind={kind} filters={applied}/>:
      kind==='general_ledger'?<Ledger business={business} data={data as Schema['LedgerReport']}/>:
      kind==='portfolio'?<Portfolio business={business} data={data as Schema['PortfolioReport']}/>:<BankBalances business={business} data={data as Schema['BankBalanceReport']}/>
  }
  return <>
    <div className="panel report-controls no-print">
      <form className="table-toolbar" onSubmit={e=>{e.preventDefault();apply(form)}}>
        {kind==='general_ledger'&&<RelationControl business={business} endpoint="reports/options/accounts" label="Cuenta contable" required value={form.account_id??''} onChange={v=>change('account_id',v)}/>}
        {kind==='portfolio'&&<><label className="field"><span>Tipo de cartera</span><select value={form.side} onChange={e=>setForm(p=>({...p,side:e.target.value,party_id:''}))}><option value="receivable">Por cobrar</option><option value="payable">Por pagar</option></select></label>
          <RelationControl business={business} endpoint={form.side==='receivable'?'reports/options/customers':'reports/options/suppliers'} label="Tercero" value={form.party_id??''} onChange={v=>change('party_id',v)}/>
          <label className="checkbox-line report-checkbox"><input type="checkbox" checked={form.overdue_only==='true'} onChange={e=>change('overdue_only',e.target.checked?'true':'')}/> Solo vencidas</label></>}
        {!['balance_sheet','portfolio'].includes(kind)&&dateInput('Desde',form.date_from??'',v=>change('date_from',v))}
        {dateInput('Hasta',form.date_to,v=>change('date_to',v),true)}
        {kind!=='portfolio'&&<RelationControl business={business} endpoint="reports/options/divisions" label="División" value={form.division_id??''} onChange={v=>change('division_id',v)}/>}
        {comparable&&<>{kind==='profit_and_loss'&&dateInput('Comparación desde',form.comparison_date_from??'',v=>change('comparison_date_from',v))}
          {dateInput('Comparación hasta',form.comparison_date_to??'',v=>change('comparison_date_to',v))}</>}
        <button className="button primary" type="submit">Consultar</button>
      </form>
      <div className="report-preset-bar">
        <div className="flex flex-wrap gap-2 items-center">
          <label className="field"><span>Informes guardados</span><select value="" onChange={e=>{
            const found=saved.data?.results.find(row=>row.id===e.target.value)
            if(found){const incoming=Object.fromEntries(Object.entries(found.filters as Record<string,unknown>).map(([k,v])=>[k,String(v)]));const next=defaults(kind,new URLSearchParams(incoming));setForm(next);apply(next)}
          }}><option value="">Seleccionar</option>{saved.data?.results.filter(row=>row.report===kind).map(row=><option key={row.id} value={row.id}>{row.name}</option>)}</select></label>
          {module.can_edit&&<button className="button secondary self-end" type="button" disabled={!ready} onClick={()=>setSaveOpen(!saveOpen)}><FloppyDisk/> Guardar filtros</button>}
          {module.can_edit&&saved.data?.results.filter(row=>row.report===kind).map(row=><button type="button" className="icon-button self-end" key={row.id} aria-label={'Eliminar informe '+row.name} title={'Eliminar '+row.name} onClick={()=>void remove(row)}><TrashBin/></button>)}
        </div>
        {ready&&query.isSuccess&&<div className="document-actions">
          <a className="button secondary" href={'/api/v1/'+businessApi(business,'reports/'+kind+'/?'+new URLSearchParams({...applied,export:'csv'}))}><ArrowDownToLine/> Exportar CSV</a>
          <button className="button secondary" type="button" onClick={()=>window.print()}><Printer/> Imprimir</button>
        </div>}
      </div>
      {saveOpen&&<form className="table-toolbar" onSubmit={e=>{e.preventDefault();void save()}}><label className="field"><span>Nombre del informe</span><input value={saveName} maxLength={128} required onChange={e=>setSaveName(e.target.value)}/></label><button className="button primary" disabled={saving}>Guardar</button><button type="button" className="button plain" onClick={()=>setSaveOpen(false)}>Cancelar</button></form>}
      {presetError!==undefined&&<ErrorMessage error={presetError}/>}
    </div>
    <article className="panel report-paper">{content}
      {paged&&query.isSuccess&&'results'in query.data&&<div className="no-print"><Pager data={query.data} page={page} setPage={n=>{setPage(n);setParams(new URLSearchParams({tab:kind,...applied,page:String(n)}))}}/></div>}</article>
  </>
}

export function ReportsWorkspace({business,module}:{business:string;module:Module}){
  const [params,setParams]=useSearchParams()
  const kind=(Object.keys(titles).includes(params.get('tab')??'')?params.get('tab'):'balance_sheet') as ReportKind
  return <><div className="page-heading no-print"><h1>Informes financieros</h1></div>
    <nav className="finance-tabs no-print" aria-label="Informes">{(Object.keys(titles) as ReportKind[]).map(key=><Link key={key} className={key===kind?'selected':''} aria-current={key===kind?'page':undefined} to={reportPath(business,key)}>{titles[key]}</Link>)}</nav>
    <ReportPanel key={kind+(kind==='general_ledger'?(params.get('account_id')??''):'')} business={business} module={module} kind={kind} params={params} setParams={setParams}/>
  </>
}

export function DashboardPanel({business}:{business:string}){
  const [end,setEnd]=useState(today()),[applied,setApplied]=useState(today())
  const query=useQuery({queryKey:['business',business,'reports','dashboard',applied],queryFn:()=>api<Schema['Dashboard']>(businessApi(business,'reports/dashboard/?date_to='+applied))})
  const data=query.data
  const hasEvolution=!!data?.evolution.some(row=>Number(row.income)!==0||Number(row.expenses)!==0)
  const max=Math.max(1,...(data?.evolution.map(row=>Math.max(Math.abs(Number(row.income)),Math.abs(Number(row.expenses))))??[]))
  const step = 10 ** Math.floor(Math.log10(max / 4))
  const tick = Math.ceil(max / (4 * step)) * step
  const axis = new Intl.NumberFormat('es-CO', {notation:'compact', maximumFractionDigits:1})
  return <section className="dashboard-finance">
    <div className="page-heading"><h2>Situación financiera</h2>
      <form className="inline-filter" onSubmit={e=>{e.preventDefault();setApplied(end)}}>{dateInput('Corte',end,setEnd,true)}<button className="button secondary">Consultar</button></form></div>
    {query.isPending?<Loading/>:query.isError?<ErrorMessage error={query.error}/>:data&&<>
      <div className="dashboard-kpis">
        {([{label:'Liquidez',value:data.liquidity,kind:'bank_balances'},{label:'Cuentas por cobrar',value:data.receivable,kind:'portfolio'},
          {label:'Cuentas por pagar',value:data.payable,kind:'portfolio'},{label:'Resultado del período',value:data.net_income,kind:'profit_and_loss'}] as const).map((item,index)=>
          <Link className="panel dashboard-kpi" key={item.label} to={reportPath(business,item.kind,{date_to:data.date_to, ...(index===2?{side:'payable'}:{})})}>
            <span>{item.label}</span><strong>{formatAmount(item.value)} <small>{data.currency_code}</small></strong>
            {index===1&&data.overdue_receivable!=null&&<span className="muted">Vencidas {formatAmount(data.overdue_receivable)}</span>}
            {index===2&&data.overdue_payable!=null&&<span className="muted">Vencidas {formatAmount(data.overdue_payable)}</span>}
          </Link>)}
      </div>
      <div className="panel dashboard-chart">
        <div className="report-paper-heading"><div><h3>Ingresos y gastos</h3><p className="muted">{data.date_from ? formatDate(data.date_from)+' – ' : 'Al '}{formatDate(data.date_to)} · {data.currency_code}</p></div>
          {hasEvolution&&<div className="chart-legend"><span className="legend-income"/> Ingresos <span className="legend-expense"/> Gastos</div>}</div>
        {hasEvolution?<div className="chart-columns" role="region" tabIndex={0} aria-label="Evolución mensual de ingresos y gastos">
          <div className="chart-axis" aria-hidden="true">
            {[4,3,2,1,0].map(value=><span key={value}>{axis.format(value*tick)}</span>)}
          </div>
          <div className="chart-months">
            {data.evolution.map(row=>{
              const description = formatDate(row.month)+' · Ingresos '+formatAmount(row.income)+' · Gastos '+formatAmount(row.expenses)
              return <div className="chart-month" key={row.month} role="img" aria-label={description} title={description}>
                <div className="chart-bars">
                  <span className="chart-income" style={{height:Math.abs(Number(row.income))/(tick*4)*100+'%'}}/>
                  <span className="chart-expense" style={{height:Math.abs(Number(row.expenses))/(tick*4)*100+'%'}}/>
                </div>
                <span>{new Date(row.month+'T12:00:00').toLocaleDateString('es-CO',{month:'short'}).slice(0,3)}</span>
              </div>
            })}
          </div>
        </div>:<div className="chart-empty"><p>Sin ingresos ni gastos contabilizados en el período.</p><Link className="record-link" to={reportPath(business,'profit_and_loss',{date_to:data.date_to})}>Consultar estado de resultados</Link></div>}
        {hasEvolution&&<div className="report-reconcile"><span>Ingresos <strong>{formatAmount(data.income)} {data.currency_code}</strong></span><span>Gastos <strong>{formatAmount(data.expenses)} {data.currency_code}</strong></span><span>Resultado <strong>{formatAmount(data.net_income)} {data.currency_code}</strong></span></div>}
      </div>
    </>}
  </section>
}
