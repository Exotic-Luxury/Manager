import { ChevronLeft, Magnifier, Pencil, Plus, TrashBin } from '@gravity-ui/icons'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent, type ReactNode } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { api, businessApi, businessPath, identifiers, fieldLabels, formatDecimal, type Module, type Page } from '../shared/api'
import { Empty, ErrorMessage, Loading, Pager } from '../shared/ui'
import { CustomValues, customResourceOptions } from './custom-fields'

export type Row = { id: string; version?: number } & Record<string, unknown>
type Option = { value: string; label: string }
export type Field = {
  name: string; label: string; kind?: 'text' | 'integer' | 'decimal' | 'date' | 'checkbox' | 'select' | 'relation' | 'options' | 'textarea' | 'json';
  required?: boolean; initial?: string | boolean | string[]; choices?: Option[]; endpoint?: string; endpointFrom?: string; valueKey?: string;
  valueFilter?: (row: Row) => boolean; readonly?: boolean; immutable?: boolean;
}
export type Catalog = {
  endpoint: string; singular: string; columns: { name: string; label: string; numeric?: boolean }[]; fields: Field[];
  exact?: string; allowCreate?: boolean; allowDelete?: boolean; ownerOnly?: boolean; resource?: string;
}
const choice = (entries: [string, string][]): Option[] => entries.map(([value, label]) => ({ value, label }))
const col = (name: string, label: string, numeric = false) => ({ name, label, numeric })
const field = (name: string, label: string, extra: Partial<Field> = {}): Field => ({ name, label, ...extra })
const text = (name: string, label: string, required = false) => field(name, label, { required })
const active = field('is_active', 'Activo', { kind: 'checkbox', initial: true })
const code = (name = 'code', label = 'Código', required = true) => text(name, label, required)
const name = text('name', 'Nombre', true)
const account = (key: string, label: string, role?: string, required = false) => field(key, label, {
  kind: 'relation', endpoint: 'ledger/accounts', required, valueFilter: row => !role || row.role === role,
})
const currency = (required = false) => field('currency_id', 'Moneda', { kind: 'relation', endpoint: 'currencies', required })
const division = field('division_id', 'División', { kind: 'relation', endpoint: 'divisions' })
const tax = field('tax_code_id', 'Código de impuesto', { kind: 'relation', endpoint: 'taxes/codes' })
const kinds = choice([['asset','Activo'],['liability','Pasivo'],['equity','Patrimonio'],['income','Ingreso'],['expense','Gasto']])
const roles = choice([['general','General'],['bank_cash','Banco o caja'],['receivable','Cuenta por cobrar'],['payable','Cuenta por pagar'],['tax','Impuestos'],['inventory','Inventario']])
const payment = field('payment_terms_days', 'Plazo de pago (días)', { kind:'integer', initial:'0' })
const description = field('billing_address','Dirección de facturación',{kind:'textarea'})

export const catalogSpecs: Record<string, Catalog> = {
  accounts: {
    endpoint:'ledger/accounts', singular:'cuenta contable', exact:'code', columns:[col('code','Código'),col('name','Cuenta'),col('group_kind','Naturaleza'),col('role','Función'),col('is_active','Estado')],
    fields:[code(),name,field('group_id','Grupo',{kind:'relation',endpoint:'ledger/account_groups',required:true}),field('role','Función',{kind:'select',choices:roles,initial:'general'}),active],
  },
  account_groups: {
    endpoint:'ledger/account_groups', singular:'grupo contable', exact:'code', columns:[col('code','Código'),col('name','Grupo'),col('kind','Naturaleza')],
    fields:[code(),name,field('kind','Naturaleza',{kind:'select',choices:kinds,required:true}),field('parent_id','Grupo padre',{kind:'relation',endpoint:'ledger/account_groups'})],
  },
  periods: {
    endpoint:'ledger/periods', singular:'período contable', columns:[col('name','Período'),col('start_date','Inicio'),col('end_date','Fin'),col('status','Estado')],
    fields:[name,field('start_date','Fecha inicial',{kind:'date',required:true}),field('end_date','Fecha final',{kind:'date',required:true})],
  },
  sequences: {
    endpoint:'ledger/sequences', singular:'secuencia', allowCreate:false,allowDelete:false,ownerOnly:true,columns:[col('kind','Documento'),col('prefix','Prefijo'),col('width','Dígitos',true),col('next_value','Siguiente número',true)],
    fields:[field('kind','Documento',{readonly:true}),text('prefix','Prefijo',true),field('width','Dígitos',{kind:'integer',required:true}),field('next_value','Siguiente número',{required:true})],
  },
  currencies: {
    endpoint:'currencies', singular:'moneda', columns:[col('currency_code','Código ISO'),col('name','Moneda'),col('decimal_places','Decimales',true),col('is_base','Base'),col('is_active','Estado')],
    fields:[field('currency_code','Moneda',{kind:'relation',endpoint:'currencies/catalog',valueKey:'code',required:true,immutable:true}),active],
  },
  rates: {
    endpoint:'currencies/rates',singular:'tasa de cambio',columns:[col('currency_code','Moneda'),col('effective_date','Vigencia'),col('rate_to_base','Tasa a moneda base',true)],
    fields:[field('currency_id','Moneda extranjera',{kind:'relation',endpoint:'currencies',required:true,valueFilter:r=>!r.is_base,immutable:true}),field('effective_date','Vigencia',{kind:'date',required:true}),field('rate_to_base','Tasa a moneda base',{kind:'decimal',required:true})],
  },
  tax_codes: {
    endpoint:'taxes/codes',singular:'código de impuesto',resource:'taxes',exact:'code',columns:[col('code','Código'),col('name','Impuesto'),col('is_active','Estado')],fields:[code(),name,active],
  },
  projects: {
    endpoint:'projects',singular:'proyecto',resource:'projects',exact:'code',columns:[col('code','Código'),col('name','Proyecto'),col('description','Descripción'),col('is_active','Estado')],
    fields:[code('code','Código',false),name,field('description','Descripción',{kind:'textarea'}),active],
  },
  divisions: {
    endpoint:'divisions',singular:'división',resource:'divisions',exact:'code',columns:[col('code','Código'),col('name','División'),col('is_active','Estado')],fields:[code(),name,active],
  },
  bank_and_cash_accounts: {
    endpoint:'bank_and_cash_accounts',singular:'cuenta bancaria o caja',resource:'bank_and_cash_accounts',exact:'code',columns:[col('code','Código'),col('name','Cuenta'),col('account_code','Cuenta contable'),col('currency_code','Moneda'),col('account_type','Tipo'),col('balance_currency','Saldo',true),col('balance_base','Saldo base',true),col('is_active','Estado')],
    fields:[code(),name,account('account_id','Cuenta contable','bank_cash',true),currency(true),field('account_type','Tipo',{kind:'select',choices:choice([['bank','Banco'],['cash','Caja']]),initial:'bank'}),text('bank_name','Banco'),text('account_number','Número de cuenta'),active],
  },
  suppliers: {
    endpoint:'suppliers',singular:'proveedor',resource:'suppliers',exact:'code',columns:[col('code','Código'),col('name','Proveedor'),col('email','Correo'),col('is_active','Estado')],
    fields:[code('code','Código',false),name,text('email','Correo electrónico'),text('phone','Teléfono'),description,text('tax_identifier','Identificación fiscal'),payment,currency(),account('control_account_id','Cuenta por pagar','payable'),division,active],
  },
  inventory_locations: {
    endpoint:'inventory_locations',singular:'almacén',resource:'inventory_locations',exact:'code',columns:[col('code','Código'),col('name','Almacén'),col('is_active','Estado')],fields:[code(),name,active],
  },
  inventory_items: {
    endpoint:'inventory_items',singular:'producto',resource:'inventory_items',exact:'item_code',columns:[col('item_code','Código de artículo'),col('name','Producto'),col('sales_price','Precio venta',true),col('purchase_price','Precio compra',true),col('is_active','Estado')],
    fields:[code('item_code','Código de artículo',false),name,text('unit_name','Unidad'),field('valuation_method','Método de valoración',{kind:'select',required:true,initial:'weighted_average_cost',choices:choice([['weighted_average_cost','Promedio móvil'],['first_in_first_out','FIFO'],['manual','Costo manual']])}),field('sales_price','Precio venta',{kind:'decimal',initial:'0'}),field('purchase_price','Precio compra',{kind:'decimal',initial:'0'}),account('inventory_account_id','Cuenta de inventario','inventory'),account('sales_account_id','Cuenta de ventas'),field('cost_account_id','Cuenta de costo de ventas',{kind:'relation',endpoint:'ledger/accounts',valueFilter:row=>row.group_kind==='expense'&&row.role==='general'}),tax,active],
  },
  non_inventory_items: {
    endpoint:'non_inventory_items',singular:'producto o servicio',resource:'non_inventory_items',exact:'code',columns:[col('code','Código'),col('name','Producto o servicio'),col('sales_price','Precio venta',true),col('purchase_price','Precio compra',true),col('is_active','Estado')],
    fields:[code('code','Código',false),name,text('unit_name','Unidad'),field('sales_price','Precio venta',{kind:'decimal',initial:'0'}),field('purchase_price','Precio compra',{kind:'decimal',initial:'0'}),account('sales_account_id','Cuenta de ventas'),account('purchase_account_id','Cuenta de compra'),tax,active],
  },
  custom_fields: {
    endpoint:'custom_fields/definitions',singular:'campo personalizado',columns:[col('code','Código'),col('name','Nombre'),col('resource','Módulo'),col('field_type','Tipo'),col('is_active','Estado')],
    fields:[code(),name,field('resource','Módulo',{kind:'select',required:true,choices:customResourceOptions}),field('field_type','Tipo',{kind:'select',required:true,choices:choice([['text','Texto'],['paragraph','Párrafo'],['qr_code','Código QR'],['image','Imagen'],['number','Número'],['date','Fecha'],['checkbox','Casilla'],['select','Selección'],['multi_select','Selección múltiple']])}),field('options','Opciones, una por línea',{kind:'options',initial:[]}),field('description','Texto de ayuda',{kind:'textarea'}),field('position','Posición',{kind:'integer',initial:'0'}),field('display_on_view','Mostrar en documento',{kind:'checkbox',initial:false}),field('show_at_top','Mostrar en encabezado',{kind:'checkbox',initial:false}),field('exclude_from_copying','Excluir al convertir o copiar',{kind:'checkbox',initial:false}),field('locked_for_manual_editing','Solo lectura',{kind:'checkbox',initial:false}),active],
  },
  business_settings: {
    endpoint:'business_settings',singular:'preferencias',allowCreate:false,allowDelete:false,columns:[col('locale','Idioma y región'),col('timezone','Zona horaria')],
    fields:[text('legal_name','Razón social'),text('billing_address','Dirección de facturación'),text('locale','Idioma y región',true),text('timezone','Zona horaria IANA',true),account('exchange_difference_account_id','Cuenta de diferencias de cambio'),account('reverse_charge_account_id','Contrapartida de impuesto inverso')],
  },
}

const labels: Record<string,string> = Object.fromEntries([...kinds,...roles,...choice([['open','Abierto'],['closed','Cerrado'],['draft','Borrador'],['posted','Contabilizado'],['reversed','Revertido'],['bank','Banco'],['cash','Caja'],['journal_entry','Asiento'],['opening_balance','Saldo inicial'],['reversal','Reverso'],['zero','Exento'],['standard','Porcentaje'],['total','Importe íntegro']])].map(o=>[o.value,o.label]))
export function display(value: unknown): string {
  if (value === null || value === undefined || value === '') return '—'
  if (typeof value === 'boolean') return value ? 'Sí' : 'No'
  if (Array.isArray(value)) return value.join(', ')
  return labels[String(value)] ?? String(value)
}

type RelationOptions = { rows: Row[]; limited: boolean }

async function loadOptions(business: string, endpoint: string, field?: string, exact = ''): Promise<RelationOptions> {
  const all: Row[] = []
  for (let page=1; ; page++) {
    const params = new URLSearchParams({page_size:'100',page:String(page)})
    if (field && exact) params.set(field, exact)
    const result = await api<Page<Row>|Row[]>(businessApi(business,endpoint+'/?'+params))
    if (Array.isArray(result)) return { rows: result, limited: false }
    all.push(...result.results)
    if (!result.next) return { rows: all, limited: false }
    // Identifiers with exact server-side filters need only the first page when browsing.
    if (field && !exact) return { rows: all, limited: true }
  }
}

export function RelationControl({ business, endpoint, label, value, onChange, required, disabled, valueKey='id', filter, labelFor }: {
  business:string; endpoint:string; label:string; value:string; onChange:(value:string,row?:Row)=>void; required?:boolean; disabled?:boolean; valueKey?:string; filter?:(row:Row)=>boolean; labelFor?:(row:Row)=>string
}) {
  const field=identifiers[endpoint]
  const [term,setTerm]=useState(''),[exact,setExact]=useState('')
  const rows=useQuery({queryKey:['business',business,'options',endpoint,exact],queryFn:()=>loadOptions(business,endpoint,field,exact)})
  const current=rows.data?.rows.find(row=>String(row[valueKey])===value)
  const selected=useQuery({
    queryKey:['business',business,endpoint,'relation',value],
    queryFn:()=>api<Row>(businessApi(business,endpoint+'/'+value+'/')),
    enabled:!!field&&!!value&&valueKey==='id'&&!!rows.data&&!current,
  })
  const options=rows.data?.rows??[]
  const exactMatches=options.filter(row=>!filter||filter(row)).length
  const available=(selected.data&&!current?[selected.data,...options]:options).filter(
    row=>String(row[valueKey])===value || !filter || filter(row)
  )
  const searchVisible=!!field&&(!!rows.data?.limited||!!exact||!!term)
  const searchLabel=fieldLabels[field]??'Identificador'
  const apply=()=>setExact(term.trim()?term:'')
  return <div className="field">
    {searchVisible&&!disabled&&<div className="relation-search">
      <label className="field"><span>{searchLabel} exacto de {label.toLowerCase()}</span>
        <div className="input-icon"><Magnifier/><input value={term} maxLength={255} onChange={e=>setTerm(e.target.value)}
          onKeyDown={e=>{if(e.key==='Enter'){e.preventDefault();apply()}}}/></div>
      </label>
      <button type="button" className="button secondary" aria-label={'Buscar '+label} onClick={apply} disabled={!term.trim()}>Buscar</button>
      {exact&&<button type="button" className="button plain" onClick={()=>{setTerm('');setExact('')}}>Limpiar</button>}
    </div>}
    <label className="field"><span>{label}</span><select aria-label={label} required={required} disabled={disabled||rows.isPending||rows.isError} value={value} onChange={e=>onChange(e.target.value,available.find(row=>String(row[valueKey])===e.target.value))}>
      <option value="">{rows.isPending?'Cargando…':rows.isError?'No disponible':exact&&exactMatches===0?'Sin coincidencias exactas':'Seleccionar'}</option>
      {value && !available.some(row=>String(row[valueKey])===value) && <option value={value}>{value}</option>}
      {available.map(row=><option key={String(row[valueKey])} value={String(row[valueKey])}>{labelFor?.(row)||[row.code??row.reference??row.item_code??row.currency_code,row.name??row.party_name].filter(Boolean).join(' · ')||display(row[valueKey])}</option>)}
    </select></label>
    {searchVisible&&!disabled&&<small className="muted" role="status">{rows.data?.limited?'Primeros 100 registros · busca por identificador exacto':exact&&!rows.isPending?(exactMatches?'Resultados de búsqueda exacta':'Sin coincidencias exactas'):''}</small>}
  </div>
}

type FormValue = string | boolean | string[] | null
function initialForm(spec: Catalog, row?: Row): Record<string,FormValue> {
  return Object.fromEntries(spec.fields.map(f=>{
    const value=row?.[f.name]
    return [f.name,value===null||value===undefined?(f.initial??(f.kind==='checkbox'?false:f.kind==='options'?[]:'')):
      f.kind==='checkbox'?Boolean(value):f.kind==='options'&&Array.isArray(value)?value.map(String):f.kind==='json'?JSON.stringify(value,null,2):String(value)]
  }))
}

export function CatalogPanel({ business,module,spec,record,tab }: {business:string;module:Module;spec:Catalog;record?:string;tab?:string}) {
  const queryString=tab?'?tab='+encodeURIComponent(tab):''
  const path=(id?:string)=>businessPath(business,module.code+(id?'/'+id:''))+queryString
  const [value,setValue]=useState('')
  const [filter,setFilter]=useState('')
  const [page,setPage]=useState(1)
  const editable=module.can_edit&&(!spec.ownerOnly||module.can_administer)
  const list=useQuery({queryKey:['business',business,spec.endpoint,'list',filter,page],enabled:!record,
    queryFn:()=>api<Page<Row>>(businessApi(business,`${spec.endpoint}/?${new URLSearchParams({page:String(page),...(spec.exact&&filter?{[spec.exact]:filter}:{})})}`))})
  const detail=useQuery({queryKey:['business',business,spec.endpoint,'detail',record],enabled:!!record&&record!=='new',
    queryFn:()=>api<Row>(businessApi(business,`${spec.endpoint}/${record}/`))})
  if (record) {
    if (record==='new') return editable&&spec.allowCreate!==false?<CatalogForm business={business} module={module} spec={spec} back={path()} editable={editable}/>:<Empty>Operación no disponible.</Empty>
    if (detail.isPending) return <Loading/>
    if (detail.isError) return <ErrorMessage error={detail.error}/>
    return <CatalogForm key={detail.data.id} business={business} module={module} spec={spec} back={path()} row={detail.data} editable={editable}/>
  }
  return <div className="panel"><form className="table-toolbar" onSubmit={e=>{e.preventDefault();setFilter(value);setPage(1)}}>
    {spec.exact&&<><label className="field search-field"><span>{spec.exact==='item_code'?'Código de artículo':'Código'} exacto</span><div className="input-icon"><Magnifier/><input value={value} onChange={e=>setValue(e.target.value)}/></div></label><button className="button secondary">Buscar</button>
      {filter&&<button type="button" className="button plain" onClick={()=>{setValue('');setFilter('');setPage(1)}}>Limpiar</button>}</>}
    {editable&&spec.allowCreate!==false&&<Link className="button primary ml-auto" to={path('new')}><Plus/> Crear {spec.singular}</Link>}
    </form>
    {list.isPending?<Loading/>:list.isError?<ErrorMessage error={list.error}/>:<>
      <div className="table-scroll" tabIndex={0} role="region" aria-label={module.label}><table><thead><tr>{spec.columns.map(c=><th key={c.name} className={c.numeric?'numeric':undefined}>{c.label}</th>)}<th>Acción</th></tr></thead>
        <tbody>{list.data.results.map(row=><tr key={row.id}>{spec.columns.map(c=><td key={c.name} className={c.numeric?'numeric':undefined}>{c.name==='is_active'?<span className={row.is_active?'status-tag active':'status-tag'}>{row.is_active?'Activo':'Inactivo'}</span>:c.numeric&&row[c.name]!=null?formatDecimal(String(row[c.name])):display(row[c.name])}</td>)}
          <td><Link className="icon-button" aria-label={`Abrir ${row.name??row.code??row.id}`} to={path(row.id)}><Pencil/></Link></td></tr>)}</tbody></table></div>
      {!list.data.results.length&&<Empty>{filter?'No se encontraron coincidencias exactas.':'Todavía no hay registros.'}</Empty>}
      <Pager data={list.data} page={page} setPage={setPage}/>
    </>}</div>
}

function CatalogForm({business,module,spec,back,row,editable}: {business:string;module:Module;spec:Catalog;back:string;row?:Row;editable:boolean}) {
  const [form,setForm]=useState(()=>initialForm(spec,row))
  const [version]=useState(row?.version)
  const [error,setError]=useState<unknown>()
  const [busy,setBusy]=useState(false)
  const client=useQueryClient()
  const navigate=useNavigate()
  const closed=spec.endpoint==='ledger/periods'&&row?.status==='closed'
  const canEdit=editable&&!closed
  const update=(name:string,value:FormValue)=>setForm(prev=>({...prev,[name]:value,...Object.fromEntries(spec.fields.filter(f=>f.endpointFrom===name).map(f=>[f.name,'']))}))
  async function mutate(method:string,action='',data?:unknown) {
    setBusy(true);setError(undefined)
    try {
      await api(businessApi(business,`${spec.endpoint}/${row?row.id+'/':''}${action}`),{
        method,headers:row?{'If-Match':`"${version}"`}:{},body:data===undefined?undefined:JSON.stringify(data),
      })
      await client.invalidateQueries({queryKey:['business',business]});navigate(back)
    } catch(err){setError(err)} finally{setBusy(false)}
  }
  function submit(event:FormEvent) {
    event.preventDefault()
    let payload: Record<string,unknown>
    try { payload=Object.fromEntries(spec.fields.filter(f=>!f.readonly&&!(row&&f.immutable)).map(f=>{
      const v=form[f.name]
      return [f.name,f.kind==='relation'?(v||null):f.kind==='integer'?Number(v):f.kind==='options'&&Array.isArray(v)?v.filter(x=>x.trim()):f.kind==='json'?JSON.parse(String(v||'{}')):f.kind==='date'&&!v?null:v]
    })) } catch {setError(new Error('La configuración JSON no es válida.'));return}
    void mutate(row?'PATCH':'POST','',payload)
  }
  return <><Link className="back-link" to={back}><ChevronLeft/> Volver</Link><div className="page-heading"><div><h1>{row?String(row.name??row.code??row.currency_code??spec.singular):`Crear ${spec.singular}`}</h1></div></div>
    <form className="panel form-panel" onSubmit={submit}>{error!==undefined&&<ErrorMessage error={error}/>}
      <fieldset disabled={!canEdit||busy}><div className="form-grid">{spec.fields.map(f=>{
        const disabled=!!f.readonly||!!(row&&f.immutable)
        const value=form[f.name]
        if(f.kind==='relation'){const endpoint=f.endpointFrom?String(form[f.endpointFrom]??''):f.endpoint!;if(!endpoint)return <label key={f.name} className="field"><span>{f.label}</span><select disabled><option>Seleccionar primero el módulo</option></select></label>;return <RelationControl key={f.name+endpoint} business={business} endpoint={endpoint} label={f.label} value={String(value??'')} onChange={v=>update(f.name,v)} required={!!f.required} disabled={disabled} valueKey={f.valueKey} filter={f.valueFilter}/>}
        if(f.kind==='checkbox')return <label key={f.name} className="checkbox-line"><input type="checkbox" disabled={disabled} checked={!!value} onChange={e=>update(f.name,e.target.checked)}/>{f.label}</label>
        return <label key={f.name} className="field"><span>{f.label}</span>
          {f.kind==='select'?<select disabled={disabled} required={f.required} value={String(value??'')} onChange={e=>update(f.name,e.target.value)}><option value="">Seleccionar</option>{f.choices?.map(o=><option value={o.value} key={o.value}>{o.label}</option>)}</select>:
          f.kind==='options'||f.kind==='textarea'||f.kind==='json'?<textarea required={f.required} disabled={disabled} rows={3} value={f.kind==='options'?(Array.isArray(value)?value.join('\n'):''):String(value??'')} onChange={e=>update(f.name,f.kind==='options'?e.target.value.split('\n'):e.target.value)}/>:
          <input required={f.required} disabled={disabled} type={f.kind==='date'?'date':f.kind==='integer'?'number':'text'} min={f.kind==='integer'?0:undefined} inputMode={f.kind==='decimal'?'decimal':undefined} value={String(value??'')} onChange={e=>update(f.name,e.target.value)}/>}
        </label>
      })}</div></fieldset>
      <div className="form-actions">
        {row&&canEdit&&spec.allowDelete!==false&&<button type="button" className="button danger" disabled={busy} onClick={()=>{if(window.confirm('¿Eliminar este registro?'))void mutate('DELETE')}}><TrashBin/> Eliminar</button>}
        {row&&spec.endpoint==='ledger/periods'&&!closed&&editable&&module.can_administer&&<button type="button" className="button secondary" disabled={busy} onClick={()=>{if(window.confirm('¿Cerrar el período? Los movimientos de estas fechas quedarán bloqueados.'))void mutate('POST','close/',{})}}>Cerrar período</button>}
        <div className="flex gap-2 ml-auto"><Link className="button secondary" to={back}>Volver</Link>{canEdit&&<button className="button primary" disabled={busy}>{busy?'Guardando…':'Guardar'}</button>}</div>
      </div>
    </form>
    {row&&(spec.resource||customResourceOptions.some(option=>option.value===spec.endpoint))&&<CustomValues business={business} resource={spec.resource??spec.endpoint} record={row.id} writable={editable}/>}
  </>
}

export function Tabs({ business,module,record,tabs }: {business:string;module:Module;record?:string;tabs:Array<{key:string;label:string;render:(tab:string)=>ReactNode}>}) {
  const [params]=useSearchParams()
  const current=tabs.find(t=>t.key===params.get('tab'))??tabs[0]
  return <><div className="page-heading"><div><p className="section-label">{module.group}</p><h1>{module.label}</h1></div></div>
    <nav className="finance-tabs" aria-label="Secciones">{tabs.map(tab=><Link key={tab.key} className={tab.key===current.key?'selected':''} aria-current={tab.key===current.key?'page':undefined} to={businessPath(business,module.code)+'?tab='+tab.key}>{tab.label}</Link>)}</nav>
    <div key={current.key+record}>{current.render(current.key)}</div></>
}
