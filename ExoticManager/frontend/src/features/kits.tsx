import { useState } from 'react'
import { Plus } from '@gravity-ui/icons'
import { api, businessApi, type Module } from '../shared/api'
import { ErrorMessage } from '../shared/ui'
import { CatalogPanel, RelationControl, Tabs, type Catalog } from './catalogs'

const kit:Catalog={
  endpoint:'inventory_kits',singular:'kit',exact:'item_code',
  columns:[{name:'item_code',label:'Código de artículo'},{name:'name',label:'Kit'},{name:'sales_price',label:'Precio de venta',numeric:true},{name:'is_active',label:'Estado'}],
  fields:[{name:'item_code',label:'Código de artículo'},{name:'name',label:'Nombre',required:true},{name:'unit_name',label:'Unidad'},
    {name:'description',label:'Descripción para venta',kind:'textarea'},{name:'sales_price',label:'Precio de venta',kind:'decimal',initial:'0',required:true},
    {name:'sales_account_id',label:'Cuenta de ingresos',kind:'relation',endpoint:'ledger/accounts',required:true,valueFilter:row=>row.group_kind==='income'&&row.role==='general'&&row.is_active===true},
    {name:'tax_code_id',label:'Impuesto',kind:'relation',endpoint:'taxes/codes'}, {name:'is_active',label:'Activo',kind:'checkbox',initial:true}],
}
const component:Catalog={
  endpoint:'inventory_kits/components',singular:'componente',
  columns:[{name:'kit_name',label:'Kit'},{name:'inventory_item_name',label:'Producto'},{name:'quantity',label:'Unidades por kit',numeric:true}],
  fields:[{name:'kit_id',label:'Kit',kind:'relation',endpoint:'inventory_kits',required:true},
    {name:'inventory_item_id',label:'Producto',kind:'relation',endpoint:'inventory_items',required:true,valueFilter:row=>row.is_active===true},
    {name:'quantity',label:'Unidades por kit',kind:'decimal',required:true,initial:'1'}],
}
export function KitWorkspace({business,module,record}:{business:string;module:Module;record?:string}){
  return <Tabs business={business} module={module} record={record} tabs={[
    {key:'kits',label:'Kits',render:tab=><CatalogPanel business={business} module={module} record={record} tab={tab} spec={kit}/>},
    {key:'components',label:'Componentes',render:tab=><CatalogPanel business={business} module={module} record={record} tab={tab} spec={component}/>},
  ]}/>
}

type ExpandedLine={inventory_item_id:string|null;account_id:string;tax_code_id:string|null;description:string;quantity:string;unit_price:string}
export function KitPicker({business,onExpand}:{business:string;onExpand:(lines:ExpandedLine[])=>void}){
  const [id,setId]=useState(''),[quantity,setQuantity]=useState('1'),[price,setPrice]=useState(''),[busy,setBusy]=useState(false),[error,setError]=useState<unknown>()
  async function add(){
    setBusy(true);setError(undefined)
    try{
      const result=await api<{lines:ExpandedLine[]}>(businessApi(business,'inventory_kits/'+id+'/expand/'),{method:'POST',body:JSON.stringify({quantity,...(price?{unit_price:price}:{})})})
      onExpand(result.lines);setId('');setQuantity('1');setPrice('')
    }catch(e){setError(e)}finally{setBusy(false)}
  }
  return <section className="form-panel"><h3>Agregar kit de inventario</h3><p className="muted small">Incluye el precio del kit y las cantidades de cada componente en el documento.</p>
    {error!==undefined&&<ErrorMessage error={error}/>}
    <div className="form-grid"><RelationControl business={business} endpoint="inventory_kits" label="Kit" value={id} onChange={(value,row)=>{setId(value);setPrice(String(row?.sales_price??''))}} filter={row=>row.is_active===true}/>
      <label className="field"><span>Cantidad de kits</span><input inputMode="decimal" value={quantity} onChange={e=>setQuantity(e.target.value)}/></label>
      <label className="field"><span>Precio por kit</span><input inputMode="decimal" value={price} onChange={e=>setPrice(e.target.value)}/></label>
    </div><button type="button" className="button secondary" disabled={!id||!quantity||busy} onClick={()=>void add()}><Plus/> Agregar kit</button>
  </section>
}
