import type { Page } from '@playwright/test'

/** Choose a month free of existing accounting periods, including prior runs. */
export async function unusedMonth(page: Page, firstYear: number, years: number, seed: string) {
  const business=page.url().match(/businesses\/([^/]+)/)?.[1]
  if (!business) throw new Error('Empresa no disponible para seleccionar período.')
  const periods: {start_date:string;end_date:string}[]=[]
  for (let number=1;;number++) {
    const response=await page.request.get('/api/v1/businesses/'+business+'/ledger/periods/?page_size=100&page='+number)
    if(!response.ok()) throw new Error('No fue posible consultar períodos contables.')
    const body=await response.json()
    periods.push(...body.results)
    if(!body.next)break
  }
  const initial=parseInt(seed.slice(0,4),16)%(years*12)
  for(let offset=0;offset<years*12;offset++){
    const index=(initial+offset)%(years*12)
    const year=String(firstYear+Math.floor(index/12)),month=String(index%12+1).padStart(2,'0')
    const start=year+'-'+month+'-01',end=year+'-'+month+'-28'
    if(!periods.some(period=>period.start_date<=end&&period.end_date>=start))return {year,month}
  }
  throw new Error('No hay meses libres en el rango de ensayo.')
}
