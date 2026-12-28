import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { api,businessApi,businessPath,formatDecimal } from '../shared/api'
import type { components } from '../shared/generated'
import { Empty,ErrorMessage,Loading,Pager } from '../shared/ui'
import { RelationControl } from './catalogs'

type Statement=components['schemas']['BankStatement']
const amount=(value:string)=>formatDecimal(value)

export function BankStatement({business,record}:{business:string;record?:string}) {
  const [bank,setBank]=useState(record&&record!=='new'?record:'')
  const [from,setFrom]=useState(''),[to,setTo]=useState('')
  const [applied,setApplied]=useState({bank:record&&record!=='new'?record:'',from:'',to:''}),[page,setPage]=useState(1)
  const query=useQuery({queryKey:['business',business,'bank_statement',applied,page],enabled:!!applied.bank,
    queryFn:()=>api<Statement>(businessApi(business,'bank_and_cash_accounts/'+applied.bank+'/statement/?'+new URLSearchParams({
      page:String(page),...(applied.from?{date_from:applied.from}:{}),...(applied.to?{date_to:applied.to}:{})
    })))})
  return <div className="panel">
    <form className="table-toolbar" onSubmit={e=>{e.preventDefault();setApplied({bank,from,to});setPage(1)}}>
      <RelationControl business={business} endpoint="bank_and_cash_accounts" label="Banco o caja" required value={bank} onChange={setBank}/>
      <label className="field"><span>Desde</span><input type="date" value={from} onChange={e=>setFrom(e.target.value)}/></label>
      <label className="field"><span>Hasta</span><input type="date" value={to} onChange={e=>setTo(e.target.value)}/></label>
      <button className="button primary">Consultar movimientos</button>
    </form>
    {!applied.bank?<Empty>Seleccione una cuenta para consultar su saldo y movimientos.</Empty>:query.isPending?<Loading/>:query.isError?<ErrorMessage error={query.error}/>:<>
      <div className="statement-metrics">
        {([['Saldo inicial',query.data.opening],['Ingresos',query.data.inflow],['Egresos',query.data.outflow],['Saldo final',query.data.closing]]).map(([caption,value])=>
          <div key={caption}><span>{caption}</span><strong>{amount(value)} <small>{query.data.currency_code}</small></strong></div>)}
      </div>
      <div className="table-scroll" tabIndex={0} role="region" aria-label="Movimientos de la cuenta"><table><thead><tr><th>Fecha</th><th>Movimiento</th><th>Concepto</th><th className="numeric">Ingreso</th><th className="numeric">Egreso</th><th className="numeric">Débito base</th><th className="numeric">Crédito base</th></tr></thead>
      <tbody>{query.data.results.map(row=><tr key={row.id}><td>{row.effective_date}</td>
        <td><Link className="record-link" to={businessPath(business,'ledger/'+row.posting_id)+'?tab=postings'}>{row.reference}</Link></td><td>{row.description}</td>
        <td className="numeric">{amount(row.debit)}</td><td className="numeric">{amount(row.credit)}</td><td className="numeric">{amount(row.debit_base)}</td><td className="numeric">{amount(row.credit_base)}</td>
      </tr>)}</tbody></table></div>
      {!query.data.results.length&&<Empty>Sin movimientos en el período seleccionado.</Empty>}
      <div className="totals-strip"><div><strong>Saldo en moneda base</strong><span>Inicial {amount(query.data.opening_base)}</span><span>Final {amount(query.data.closing_base)}</span></div></div>
      <Pager data={query.data} page={page} setPage={setPage}/>
    </>}
  </div>
}
