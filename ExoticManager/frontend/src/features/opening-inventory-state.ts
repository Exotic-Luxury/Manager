import { formatDecimal } from '../shared/api'
import type { components } from '../shared/generated'

type OpeningRecord=components['schemas']['Opening']['inventory'][number]
type LocationState={key:string;location_id:string;quantity:string}
export type CommitmentState={key:string;direction:'receive'|'deliver';party_id:string;quantity:string}
export type InitialStock={key:string;inventory_item_id:string;division_id:string;value_base:string;owned_quantity?:string;locations:LocationState[];commitments:CommitmentState[]}
export const stockKey=()=>crypto.randomUUID()
export const initializeStock=(items:OpeningRecord[]):InitialStock[]=>items.map(item=>({
  key:item.id,inventory_item_id:item.inventory_item_id,division_id:item.division_id??'',value_base:formatDecimal(item.value_base),owned_quantity:formatDecimal(item.owned_quantity),
  locations:item.locations.map(location=>({key:location.id,location_id:location.location_id,quantity:formatDecimal(location.quantity)})),
  commitments:item.commitments.map(row=>({key:row.id,direction:row.supplier_id?'receive':'deliver',party_id:row.supplier_id??row.customer_id??'',quantity:formatDecimal(row.quantity)})),
}))
export const openingStockPayload=(items:InitialStock[])=>items.map(item=>({inventory_item_id:item.inventory_item_id,division_id:item.division_id||null,value_base:item.value_base,
  locations:item.locations.map(({location_id,quantity})=>({location_id,quantity})),commitments:item.commitments.map(row=>({[row.direction==='receive'?'supplier_id':'customer_id']:row.party_id,quantity:row.quantity}))}))

