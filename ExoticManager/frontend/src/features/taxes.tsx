import { Plus, TrashBin, ChevronLeft } from '@gravity-ui/icons'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { api,businessApi,businessPath,type Module,type Page } from '../shared/api'
import type { components } from '../shared/generated'
import { Empty,ErrorMessage,Loading,Pager } from '../shared/ui'
import { display,RelationControl } from './catalogs'

type Rate=components['schemas']['TaxRate']
type Quote=components['schemas']['TaxCalculationResult']
type Component={name:string;percentage:string;account_id:string|null}
const blank=():Component=>({name:'',percentage:'0',account_id:null})

export function TaxRates({business,module,record}:{business:string;module:Module;record?:string}){
  const [page,setPage]=useState(1)
  const query=useQuery({queryKey:['business',business,'tax_rates','list',page],enabled:!record,
    queryFn:()=>api<Page<Rate>>(businessApi(business,`taxes/rates/?page=${page}`))})
  const detail=useQuery({queryKey:['business',business,'tax_rates',record],enabled:!!record&&record!=='new',
    queryFn:()=>api<Rate>(businessApi(business,`taxes/rates/${record}/`))})
  const path=(id?:string)=>businessPath(business,'taxes'+(id?'/'+id:''))+'?tab=rates'
  if(record==='new')return module.can_edit?<TaxRateForm business={business} back={path()}/>:<Empty>Operación no disponible.</Empty>
  if(record){
    if(detail.isPending)return <Loading/>
    if(detail.isError)return <ErrorMessage error={detail.error}/>
    return <><Link className="back-link" to={path()}><ChevronLeft/> Tarifas</Link><div className="page-heading"><div><h1>{detail.data.tax_code_name}</h1><p className="muted">Vigente desde {detail.data.effective_date} · {display(detail.data.mode)}</p></div></div>
      <div className="panel"><div className="table-scroll" tabIndex={0} role="region" aria-label="Componentes del impuesto"><table><thead><tr><th>Componente</th><th>Porcentaje</th></tr></thead><tbody>{detail.data.components.map(c=><tr key={c.id}><td>{c.name}</td><td>{c.percentage}%</td></tr>)}</tbody></table></div>{!detail.data.components.length&&<Empty>Impuesto exento.</Empty>}</div></>
  }
  return <div className="panel"><div className="table-toolbar justify-end">{module.can_edit&&<Link className="button primary" to={path('new')}><Plus/> Publicar tarifa</Link>}</div>
    {query.isPending?<Loading/>:query.isError?<ErrorMessage error={query.error}/>:<><div className="table-scroll" tabIndex={0} role="region" aria-label="Tarifas de impuestos"><table><thead><tr><th>Impuesto</th><th>Vigencia</th><th>Modalidad</th><th>Inversión</th></tr></thead>
      <tbody>{query.data.results.map(rate=><tr key={rate.id}><td><Link className="record-link" to={path(rate.id)}>{rate.tax_code_name}</Link></td><td>{rate.effective_date}</td><td>{display(rate.mode)}</td><td>{rate.reverse_charge?'Sí':'No'}</td></tr>)}</tbody></table></div>
      {!query.data.results.length&&<Empty>No hay tarifas publicadas.</Empty>}<Pager data={query.data} page={page} setPage={setPage}/></>}</div>
}
function TaxRateForm({business,back}:{business:string;back:string}){
  const [code,setCode]=useState('')
  const [date,setDate]=useState('')
  const [mode,setMode]=useState('standard')
  const [reverse,setReverse]=useState(false)
  const [parts,setParts]=useState<Component[]>([blank()])
  const [error,setError]=useState<unknown>()
  const [busy,setBusy]=useState(false)
  const navigate=useNavigate()
  const client=useQueryClient()
  async function submit(e:FormEvent){
    e.preventDefault()
    if(!window.confirm('¿Publicar esta tarifa? Las tarifas publicadas conservan su versión histórica.'))return
    setBusy(true);setError(undefined)
    try{await api(businessApi(business,'taxes/rates/'),{method:'POST',body:JSON.stringify({tax_code_id:code,effective_date:date,mode,reverse_charge:reverse,components:mode==='zero'?[]:parts})})
      await client.invalidateQueries({queryKey:['business',business]});navigate(back)}catch(err){setError(err)}finally{setBusy(false)}
  }
  function update(index:number,key:keyof Component,value:string|null){setParts(old=>old.map((p,i)=>i===index?{...p,[key]:value}:p))}
  return <><Link className="back-link" to={back}><ChevronLeft/> Tarifas</Link><div className="page-heading"><h1>Nueva tarifa de impuesto</h1></div>
    <form className="panel form-panel" onSubmit={submit}>{error!==undefined&&<ErrorMessage error={error}/>}<div className="form-grid">
      <RelationControl business={business} endpoint="taxes/codes" label="Código de impuesto" value={code} required onChange={setCode}/>
      <label className="field"><span>Vigente desde</span><input type="date" required value={date} onChange={e=>setDate(e.target.value)}/></label>
      <label className="field"><span>Modalidad</span><select value={mode} onChange={e=>{const value=e.target.value;setMode(value);setReverse(false);setParts(value==='total'?[{...blank(),percentage:'100'}]:[blank()])}}>
        <option value="standard">Porcentaje</option><option value="zero">Exento</option><option value="total">Importe íntegro como impuesto</option></select></label>
      <label className="checkbox-line"><input type="checkbox" disabled={mode!=='standard'} checked={reverse} onChange={e=>setReverse(e.target.checked)}/> Inversión del sujeto pasivo</label>
    </div>{mode!=='zero'&&<><h2 className="mt-6">Componentes</h2>{parts.map((part,i)=><div key={i} className="component-row">
      <label className="field"><span>Nombre {i+1}</span><input required value={part.name} onChange={e=>update(i,'name',e.target.value)}/></label>
      <label className="field"><span>Porcentaje {i+1}</span><input required disabled={mode==='total'} inputMode="decimal" value={part.percentage} onChange={e=>update(i,'percentage',e.target.value)}/></label>
      <RelationControl business={business} endpoint="ledger/accounts" label="Cuenta del impuesto" filter={r=>r.role==='tax'} value={part.account_id??''} onChange={v=>update(i,'account_id',v||null)} required={part.percentage!=='0'}/>
      {mode==='standard'&&parts.length>1&&<button className="icon-button" type="button" aria-label="Eliminar componente" onClick={()=>setParts(old=>old.filter((_,k)=>i!==k))}><TrashBin/></button>}
    </div>)}{mode==='standard'&&parts.length<20&&<button className="button secondary mt-3" type="button" onClick={()=>setParts(old=>[...old,blank()])}><Plus/> Agregar componente</button>}</>}
    <div className="form-actions justify-end"><Link className="button secondary" to={back}>Cancelar</Link><button className="button primary" disabled={busy}>Publicar tarifa</button></div></form></>
}

export function TaxPreview({business}:{business:string}){
  const [code,setCode]=useState(''),[currency,setCurrency]=useState(''),[date,setDate]=useState(''),[value,setValue]=useState('0'),[inclusive,setInclusive]=useState(false)
  const [quote,setQuote]=useState<Quote>(),[error,setError]=useState<unknown>(),[busy,setBusy]=useState(false)
  async function submit(e:FormEvent){e.preventDefault();setError(undefined);setBusy(true);setQuote(undefined)
    try{setQuote(await api<Quote>(businessApi(business,'taxes/calculate/'),{method:'POST',body:JSON.stringify({tax_code_id:code,currency_id:currency,effective_date:date,amount:value,amount_includes_tax:inclusive})}))}
    catch(err){setError(err)}finally{setBusy(false)}}
  return <><form className="panel form-panel" onSubmit={submit}>{error!==undefined&&<ErrorMessage error={error}/>}<div className="form-grid">
    <RelationControl business={business} endpoint="taxes/codes" label="Código de impuesto" value={code} onChange={setCode} required/>
    <RelationControl business={business} endpoint="currencies" label="Moneda" value={currency} onChange={setCurrency} required/>
    <label className="field"><span>Fecha</span><input type="date" value={date} required onChange={e=>setDate(e.target.value)}/></label>
    <label className="field"><span>Importe</span><input inputMode="decimal" value={value} required onChange={e=>setValue(e.target.value)}/></label>
    <label className="checkbox-line"><input type="checkbox" checked={inclusive} onChange={e=>setInclusive(e.target.checked)}/> Importe incluye impuesto</label>
    </div><button className="button primary mt-5" disabled={busy}>Calcular</button></form>
    {quote&&<div className="panel form-panel mt-4"><h2>Resultado · {quote.currency_code}</h2><dl className="details mt-4"><dt>Base</dt><dd>{quote.base_amount}</dd><dt>Impuesto</dt><dd>{quote.tax_amount}</dd><dt>Total</dt><dd className="font-bold">{quote.total_amount}</dd></dl>
      {quote.components.length>0&&<div className="table-scroll mt-4" tabIndex={0} role="region" aria-label="Cálculo por componente"><table><thead><tr><th>Componente</th><th>Tasa</th><th>Importe</th></tr></thead><tbody>{quote.components.map((c,i)=><tr key={i}><td>{c.name}</td><td>{c.percentage}%</td><td>{c.amount}</td></tr>)}</tbody></table></div>}</div>}</>
}
