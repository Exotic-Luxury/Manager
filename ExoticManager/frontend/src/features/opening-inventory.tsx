import { Plus, TrashBin } from '@gravity-ui/icons'
import { RelationControl } from './catalogs'

import { stockKey as key, type InitialStock, type CommitmentState } from './opening-inventory-state'

export function OpeningInventoryEditor({business,items,editable,onChange}:{business:string;items:InitialStock[];editable:boolean;onChange:(items:InitialStock[])=>void}){
  const update=(id:string,patch:Partial<InitialStock>)=>onChange(items.map(item=>item.key===id?{...item,...patch}:item))
  return <section className="form-panel"><div className="document-section-heading"><h2>Existencias iniciales</h2>{editable&&<button type="button" className="button secondary" onClick={()=>onChange([...items,{key:key(),inventory_item_id:'',division_id:'',value_base:'0',locations:[],commitments:[]}])}><Plus/> Agregar producto</button>}</div>
    {editable&&<p className="muted small">Registra las cantidades físicas por almacén y las entregas pendientes de apertura. Los débitos de inventario de las partidas contables deben coincidir con el valor inicial por cuenta y división.</p>}
    {items.map((item,index)=><div key={item.key} className="document-line"><div className="line-heading"><strong>Producto {index+1}</strong>{editable&&<button type="button" className="icon-button" aria-label={`Eliminar producto inicial ${index+1}`} onClick={()=>onChange(items.filter(row=>row.key!==item.key))}><TrashBin/></button>}</div>
      <div className="form-grid"><RelationControl business={business} endpoint="inventory_items" label={`Producto inicial ${index+1}`} value={item.inventory_item_id} required disabled={!editable} onChange={value=>update(item.key,{inventory_item_id:value})} filter={row=>row.is_active===true}/>
        <RelationControl business={business} endpoint="divisions" label={`División inicial ${index+1}`} value={item.division_id} disabled={!editable} onChange={value=>update(item.key,{division_id:value})}/>
        <label className="field"><span>Valor base inicial {index+1}</span><input inputMode="decimal" required disabled={!editable} value={item.value_base} onChange={event=>update(item.key,{value_base:event.target.value})}/></label>
        {!editable&&<p>Cantidad propia: {item.owned_quantity}</p>}
      </div>
      <div className="document-section-heading"><h3>Existencias físicas</h3>{editable&&<button type="button" className="button secondary" onClick={()=>update(item.key,{locations:[...item.locations,{key:key(),location_id:'',quantity:'1'}]})}>Agregar almacén</button>}</div>
      {item.locations.map((location,position)=><div key={location.key} className="form-grid">
        <RelationControl business={business} endpoint="inventory_locations" label={`Almacén inicial ${index+1}.${position+1}`} value={location.location_id} required disabled={!editable} onChange={value=>update(item.key,{locations:item.locations.map(row=>row.key===location.key?{...row,location_id:value}:row)})}/>
        <label className="field"><span>Cantidad física {index+1}.{position+1}</span><input inputMode="decimal" required disabled={!editable} value={location.quantity} onChange={event=>update(item.key,{locations:item.locations.map(row=>row.key===location.key?{...row,quantity:event.target.value}:row)})}/></label>
        {editable&&<button type="button" className="icon-button self-end" aria-label={`Eliminar almacén inicial ${index+1}.${position+1}`} onClick={()=>update(item.key,{locations:item.locations.filter(row=>row.key!==location.key)})}><TrashBin/></button>}
      </div>)}
      <div className="document-section-heading"><h3>Compromisos iniciales</h3>{editable&&<button type="button" className="button secondary" onClick={()=>update(item.key,{commitments:[...item.commitments,{key:key(),direction:'receive',party_id:'',quantity:'1'}]})}>Agregar compromiso</button>}</div>
      {item.commitments.map((row,position)=><div key={row.key} className="form-grid"><label className="field"><span>Tipo de compromiso {index+1}.{position+1}</span><select value={row.direction} disabled={!editable} onChange={event=>update(item.key,{commitments:item.commitments.map(entry=>entry.key===row.key?{...entry,direction:event.target.value as CommitmentState['direction'],party_id:''}:entry)})}><option value="receive">Por recibir de proveedor</option><option value="deliver">Por entregar a cliente</option></select></label>
        <RelationControl business={business} endpoint={row.direction==='receive'?'suppliers':'customers'} label={`Tercero inicial ${index+1}.${position+1}`} value={row.party_id} required disabled={!editable} onChange={value=>update(item.key,{commitments:item.commitments.map(entry=>entry.key===row.key?{...entry,party_id:value}:entry)})}/>
        <label className="field"><span>Cantidad pendiente {index+1}.{position+1}</span><input inputMode="decimal" required disabled={!editable} value={row.quantity} onChange={event=>update(item.key,{commitments:item.commitments.map(entry=>entry.key===row.key?{...entry,quantity:event.target.value}:entry)})}/></label>
        {editable&&<button type="button" className="icon-button self-end" aria-label={`Eliminar compromiso ${index+1}.${position+1}`} onClick={()=>update(item.key,{commitments:item.commitments.filter(entry=>entry.key!==row.key)})}><TrashBin/></button>}
      </div>)}
    </div>)}
  </section>
}
