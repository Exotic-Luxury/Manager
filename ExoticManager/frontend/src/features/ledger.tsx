import { ChevronLeft, ChevronRight } from '@gravity-ui/icons'
import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { api,businessApi,businessPath,formatDecimal,type Module,type Page } from '../shared/api'
import type { components } from '../shared/generated'
import { Empty, ErrorMessage, Loading, Pager } from '../shared/ui'
import { display } from './catalogs'

type Posting=components['schemas']['Posting']
type Trial=components['schemas']['TrialBalance']

export function LedgerPostings({business,record,modules}:{business:string;record?:string;modules:Module[]}){
  const [page,setPage]=useState(1)
  const query=useQuery({queryKey:['business',business,'ledger','postings',page],queryFn:()=>api<Page<Posting>>(businessApi(business,`ledger/postings/?page=${page}`)),enabled:!record})
  const detail=useQuery({queryKey:['business',business,'posting',record],queryFn:()=>api<Posting>(businessApi(business,`ledger/postings/${record}/`)),enabled:!!record})
  const path=(id?:string)=>businessPath(business,'ledger'+(id?'/'+id:''))+'?tab=postings'
  if(record){if(detail.isPending)return <Loading/>;if(detail.isError)return <ErrorMessage error={detail.error}/>
    const p=detail.data
    const showProjects=modules.some(module=>module.code==='projects')&&p.lines.some(line=>line.project_id)
    return <><Link className="back-link" to={path()}><ChevronLeft/> Libro mayor</Link><div className="page-heading"><div><h1>{p.reference}</h1><p className="muted">{p.effective_date} · {p.description}</p></div>
      <Link className="button secondary" to={businessPath(business,`${({opening_balance:'opening_balances',journal_entry:'journal_entries',purchase_invoice:'purchase_invoices',sales_invoice:'sales_invoices',credit_note:'credit_notes',debit_note:'debit_notes',credit_note_application:'credit_notes',debit_note_application:'debit_notes',inventory_cost:'sales_invoices',inventory_write_off:'inventory_write_offs',inventory_adjustment:'inventory_items',inventory_credit_return:'credit_notes',inter_account_transfer:'inter_account_transfers',fixed_asset_acquisition:'fixed_assets',fixed_asset_disposal:'fixed_assets',intangible_asset_acquisition:'intangible_assets',intangible_asset_disposal:'intangible_assets',depreciation_entry:'depreciation_entries',amortization_entry:'amortization_entries',late_payment_fee:'late_payment_fees',billable_time:'billable_time',billable_time_settlement:'billable_time',withholding_tax_receipt:'withholding_tax_receipts',investment_transaction:'investments',investment_valuation:'investments',capital_transaction:'capital_accounts',special_account_transaction:'special_accounts',payslip:'payslips',expense_claim:'expense_claims',employee_settlement:'employees',expense_claim_reimbursement:'expense_claims',payment:'payments',receipt:'receipts'} as Record<string,string>)[p.source_kind]??'journal_entries'}/${p.resource_document_id??p.document_id}`)+(p.source_kind==='billable_time_settlement'?'?tab=settlements':p.source_kind==='investment_valuation'?'?tab=valuations':['investment_transaction','capital_transaction','special_account_transaction'].includes(p.source_kind)?'?tab=transactions':p.source_kind==='employee_settlement'?'?tab=payments':p.source_kind==='expense_claim_reimbursement'?'?tab=reimbursements':p.source_kind==='inventory_adjustment'?'?tab=valuation':p.source_kind.endsWith('_acquisition')?'?tab=acquisitions':p.source_kind.endsWith('_disposal')?'?tab=disposals':'')}>Documento de origen</Link></div>
      <div className="panel"><div className="table-scroll" tabIndex={0} role="region" aria-label="Partidas del asiento"><table><thead><tr><th>Cuenta</th><th>Moneda</th><th>Tasa</th><th>Débito</th><th>Crédito</th><th>Débito base</th><th>Crédito base</th>{showProjects&&<th>Proyecto</th>}</tr></thead>
        <tbody>{p.lines.map(l=><tr key={l.id}><td>{l.account_code} · {l.account_name}</td><td>{l.currency_code}</td><td>{formatDecimal(l.exchange_rate)}</td><td>{formatDecimal(l.debit)}</td><td>{formatDecimal(l.credit)}</td><td>{formatDecimal(l.debit_base)}</td><td>{formatDecimal(l.credit_base)}</td>{showProjects&&<td>{l.project_id?<Link className="record-link" to={businessPath(business,'projects/'+l.project_id)}>Ver proyecto</Link>: '—'}</td>}</tr>)}</tbody></table></div>
      <div className="totals-strip"><div><strong>{p.base_currency_code}</strong><span>Débito {formatDecimal(p.debit_total)}</span><span>Crédito {formatDecimal(p.credit_total)}</span></div></div></div></>
  }
  return <div className="panel">{query.isPending?<Loading/>:query.isError?<ErrorMessage error={query.error}/>:<><div className="table-scroll" tabIndex={0} role="region" aria-label="Asientos del libro mayor"><table><thead><tr><th>Referencia</th><th>Fecha</th><th>Concepto</th><th>Débito base</th><th>Crédito base</th><th>Acción</th></tr></thead>
    <tbody>{query.data.results.map(p=><tr key={p.id}><td className="mono">{p.reference}</td><td>{p.effective_date}</td><td>{p.description}</td><td>{formatDecimal(p.debit_total)}</td><td>{formatDecimal(p.credit_total)}</td><td><Link className="icon-button" aria-label={'Abrir '+p.reference} to={path(p.id)}><ChevronRight/></Link></td></tr>)}</tbody></table></div>
    {!query.data.results.length&&<Empty>El libro mayor todavía no contiene movimientos.</Empty>}<Pager data={query.data} page={page} setPage={setPage}/></>}</div>
}

export function TrialBalance({business}:{business:string}){
  const [date,setDate]=useState('')
  const [cutoff,setCutoff]=useState('')
  const q=useQuery({queryKey:['business',business,'trial_balance',cutoff],queryFn:()=>api<Trial>(businessApi(business,'ledger/trial_balance/'+(cutoff?'?date_to='+cutoff:'')))})
  return <div className="panel"><form className="table-toolbar" onSubmit={e=>{e.preventDefault();setCutoff(date)}}><label className="field"><span>Hasta la fecha</span><input type="date" value={date} onChange={e=>setDate(e.target.value)}/></label><button className="button primary">Consultar</button></form>
    {q.isPending?<Loading/>:q.isError?<ErrorMessage error={q.error}/>:<><div className="totals-strip"><div><span className="muted">{q.data.currency_code}</span><strong>Débitos {formatDecimal(q.data.total_debit)}</strong><strong>Créditos {formatDecimal(q.data.total_credit)}</strong><span className={q.data.balanced?'status-tag active':'status-tag'}>{q.data.balanced?'Balanceado':'Descuadrado'}</span></div></div>
    <div className="table-scroll" tabIndex={0} role="region" aria-label="Balance de comprobación"><table><thead><tr><th>Código</th><th>Cuenta</th><th>Naturaleza</th><th>Débitos</th><th>Créditos</th><th>Saldo débito</th></tr></thead><tbody>
    {q.data.accounts.map(a=><tr key={a.account_id}><td className="mono">{a.account_code}</td><td>{a.account_name}</td><td>{display(a.kind)}</td><td>{formatDecimal(a.debit)}</td><td>{formatDecimal(a.credit)}</td><td className="font-semibold">{formatDecimal(a.balance)}</td></tr>)}</tbody></table></div></>}
  </div>
}
