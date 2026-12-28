import AxeBuilder from '@axe-core/playwright'
import {expect,test} from '@playwright/test'

test('vincular recepción autónoma a una factura posterior',async({page})=>{
  test.setTimeout(120000)
  test.skip(!process.env.E2E_LINKS_USER||!process.env.E2E_LINKS_PASSWORD,'Requiere empresa de ensayo')
  await page.goto('/')
  await page.getByLabel('Usuario',{exact:true}).fill(process.env.E2E_LINKS_USER!)
  await page.getByLabel('Contraseña',{exact:true}).fill(process.env.E2E_LINKS_PASSWORD!)
  await page.getByRole('button',{name:'Ingresar',exact:true}).click()
  const company=page.getByRole('link',{name:/ExoticManager · Vínculos fase 8/}),guide=page.locator('dialog.guide-dialog[open]')
  await expect(company).toBeVisible()
  await guide.waitFor({state:'visible',timeout:5000}).catch(()=>undefined)
  if(await guide.isVisible())await guide.getByRole('button',{name:'Omitir guía'}).click()
  await company.click()
  const business=page.url().match(/businesses\/([^/]+)/)?.[1],csrf=(await page.context().cookies()).find(c=>c.name==='csrftoken')?.value
  if(!business||!csrf)throw new Error('Empresa de prueba no disponible')
  const prefix='/api/v1/businesses/'+business+'/',ui='/businesses/'+business+'/'
  const headers={'X-CSRFToken':csrf,Origin:new URL(page.url()).origin}
  const create=async(resource:string,data:Record<string,unknown>)=>{const r=await page.request.post(prefix+resource+'/',{headers,data});expect(r.status(),await r.text()).toBe(201);return r.json()}
  const action=async(resource:string,doc:{id:string;version:number},verb:string)=>{const r=await page.request.post(prefix+resource+'/'+doc.id+'/'+verb+'/',{headers:{...headers,'If-Match':`"${doc.version}"`},data:{}});expect(r.status(),await r.text()).toBe(200);return r.json()}
  const get=async(path:string)=>{const r=await page.request.get(prefix+path);expect(r.status(),await r.text()).toBe(200);return r.json()}
  const token=crypto.randomUUID().slice(0,8),asset=await create('ledger/account_groups',{code:'A'+token,name:'Activo',kind:'asset'}),liability=await create('ledger/account_groups',{code:'L'+token,name:'Pasivo',kind:'liability'})
  const inventory=await create('ledger/accounts',{code:'INV'+token,name:'Inventario',group_id:asset.id,role:'inventory'}),payable=await create('ledger/accounts',{code:'AP'+token,name:'Proveedores',group_id:liability.id,role:'payable'})
  const item=await create('inventory_items',{item_code:'VIN-'+token,name:'Producto',inventory_account_id:inventory.id}),supplier=await create('suppliers',{code:'S-'+token,name:'Proveedor '+token,control_account_id:payable.id}),warehouse=await create('inventory_locations',{code:'A'+token,name:'Principal'})
  const currency=(await get('currencies/')).results.find((r:{is_base:boolean})=>r.is_base)
  if(!(await get('ledger/periods/?page_size=100')).results.some((r:{start_date:string;end_date:string})=>r.start_date<='2026-12-17'&&r.end_date>='2026-12-19'))await create('ledger/periods',{name:'Diciembre',start_date:'2026-12-01',end_date:'2026-12-31'})
  const receipt=await create('goods_receipts',{party_id:supplier.id,location_id:warehouse.id,reference:'R-'+token,document_date:'2026-12-17',lines:[{inventory_item_id:item.id,quantity:'5'}]})
  await action('goods_receipts',receipt,'confirm')
  const purchase=await create('purchase_invoices',{party_id:supplier.id,currency_id:currency.id,reference:'P-'+token,document_date:'2026-12-19',due_date:'2026-12-19',lines:[{inventory_item_id:item.id,quantity:'5',unit_price:'10'}]})
  await action('purchase_invoices',purchase,'post')
  await page.goto(ui+'goods_receipts/'+receipt.id)
  await page.getByRole('combobox',{name:'Factura contabilizada',exact:true}).selectOption(purchase.id)
  await page.getByRole('button',{name:'Vincular factura',exact:true}).click()
  await expect(page.getByRole('link',{name:'P-'+token,exact:true})).toBeVisible()
  await page.getByRole('link',{name:'P-'+token,exact:true}).click()
  await expect(page.getByRole('link',{name:'R-'+token,exact:true})).toBeVisible()
  await page.getByRole('link',{name:'R-'+token,exact:true}).click()
  const scan=async()=>expect((await new AxeBuilder({page}).withTags(['wcag2a','wcag2aa','wcag21a','wcag21aa','wcag22aa']).analyze()).violations).toEqual([])
  await scan()
  await page.setViewportSize({width:320,height:800})
  expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(321)
  await scan()
  await page.screenshot({path:'../var/phase8-stock-links-browser.png'})
  page.once('dialog',d=>d.accept())
  await page.getByRole('button',{name:'Desvincular',exact:true}).click()
  await expect(page.getByText('Histórico',{exact:true})).toBeVisible()
})
