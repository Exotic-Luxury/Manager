import { lazy, Suspense } from 'react'
import type { Module } from '../shared/api'
import { Empty,Loading } from '../shared/ui'
import { catalogSpecs,CatalogPanel,Tabs } from './catalogs'
import { JournalScreen } from './journal'
import { LedgerPostings,TrialBalance } from './ledger'
import { TaxPreview,TaxRates } from './taxes'
import { BankStatement } from './treasury'
import { ProjectsWorkspace } from './projects'
const InventoryValuation = lazy(() => import('./valuation').then(module => ({ default: module.InventoryValuation })))
const History = lazy(() => import('./history').then(module => ({ default: module.History })))

export const financeResources=new Set(['ledger','currencies','taxes','divisions','bank_and_cash_accounts','journal_entries','opening_balances','custom_fields','business_settings','suppliers','inventory_items','non_inventory_items','audit','projects'])

export function FinanceWorkspace({business,module,modules,record}:{business:string;module:Module;modules:Module[];record?:string}){
  const catalog=(key:string,tab?:string)=><CatalogPanel business={business} module={module} spec={catalogSpecs[key]} record={record} tab={tab}/>
  if(module.code==='journal_entries'||module.code==='opening_balances')return <JournalScreen business={business} module={module} modules={modules} record={record}/>
  if(module.code==='projects')return <ProjectsWorkspace business={business} module={module} record={record}/>
  if(module.code==='audit')return <Suspense fallback={<Loading/>}><History business={business} modules={modules}/></Suspense>
  if(module.code==='ledger')return <Tabs business={business} module={module} record={record} tabs={[
    {key:'accounts',label:'Cuentas',render:tab=>catalog('accounts',tab)},
    {key:'groups',label:'Grupos',render:tab=>catalog('account_groups',tab)},
    {key:'periods',label:'Períodos',render:tab=>catalog('periods',tab)},
    {key:'sequences',label:'Numeración',render:tab=>catalog('sequences',tab)},
    {key:'postings',label:'Libro mayor',render:()=> <LedgerPostings business={business} record={record} modules={modules}/>},
    {key:'trial_balance',label:'Balance de comprobación',render:()=> <TrialBalance business={business}/>},
  ]}/>
  if(module.code==='inventory_items')return <Tabs business={business} module={module} record={record} tabs={[
    {key:'items',label:'Productos',render:tab=>catalog('inventory_items',tab)},
    {key:'valuation',label:'Valoración',render:()=> <Suspense fallback={<Loading/>}><InventoryValuation business={business} record={record} canEdit={module.can_edit} canReadLedger={modules.some(item=>item.code==='ledger')}/></Suspense>},
  ]}/>
  if(module.code==='currencies')return <Tabs business={business} module={module} record={record} tabs={[
    {key:'currencies',label:'Monedas',render:tab=>catalog('currencies',tab)},
    {key:'rates',label:'Tasas de cambio',render:tab=>catalog('rates',tab)},
  ]}/>
  if(module.code==='taxes')return <Tabs business={business} module={module} record={record} tabs={[
    {key:'codes',label:'Códigos',render:tab=>catalog('tax_codes',tab)},
    {key:'rates',label:'Tarifas',render:()=> <TaxRates business={business} module={module} record={record}/>},
    {key:'calculate',label:'Calcular impuesto',render:()=> <TaxPreview business={business}/>},
  ]}/>
  if(module.code==='bank_and_cash_accounts')return <Tabs business={business} module={module} record={record} tabs={[
    {key:'accounts',label:'Cuentas',render:tab=>catalog('bank_and_cash_accounts',tab)},
    {key:'statement',label:'Movimientos',render:()=> <BankStatement business={business} record={record}/>},
  ]}/>
  if(catalogSpecs[module.code])return <>{!record&&<div className="page-heading"><div><p className="section-label">{module.group}</p><h1>{module.label}</h1></div></div>}{catalog(module.code)}</>
  return <Empty>Módulo no disponible.</Empty>
}
