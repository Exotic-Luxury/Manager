import AxeBuilder from '@axe-core/playwright'
import {expect,test} from '@playwright/test'

test('recargo de mora y saldo de la factura',async({page})=>{
 test.setTimeout(90000)
 test.skip(!process.env.E2E_CHARGES_USER||!process.env.E2E_CHARGES_PASSWORD,'Requiere empresa de ensayo')
 await page.goto('/')
 await page.getByLabel('Usuario',{exact:true}).fill(process.env.E2E_CHARGES_USER!)
 await page.getByLabel('Contraseña',{exact:true}).fill(process.env.E2E_CHARGES_PASSWORD!)
 await page.getByRole('button',{name:'Ingresar',exact:true}).click()
 const guide=page.locator('dialog.guide-dialog[open]'),company=page.getByRole('link',{name:/ExoticManager · Servicios fase 8/})
 await expect(company).toBeVisible()
 await guide.waitFor({state:'visible',timeout:5000}).catch(()=>undefined)
 if(await guide.isVisible())await guide.getByRole('button',{name:'Omitir guía'}).click()
 await company.click()
 const business=page.url().match(/businesses\/([^/]+)/)?.[1],csrf=(await page.context().cookies()).find(cookie=>cookie.name==='csrftoken')?.value
 if(!business||!csrf)throw new Error('Empresa de prueba no disponible')
 const prefix='/api/v1/businesses/'+business+'/',ui='/businesses/'+business+'/'
 const headers={'X-CSRFToken':csrf,Origin:new URL(page.url()).origin}
 const create=async(resource:string,data:Record<string,unknown>)=>{const r=await page.request.post(prefix+resource+'/',{headers,data});expect(r.status(),await r.text()).toBe(201);return r.json()}
 const get=async(path:string)=>{const r=await page.request.get(prefix+path);expect(r.status(),await r.text()).toBe(200);return r.json()}
 const scan=async()=>expect((await new AxeBuilder({page}).withTags(['wcag2a','wcag2aa','wcag21a','wcag21aa','wcag22aa']).analyze()).violations).toEqual([])
 const suffix=crypto.randomUUID().slice(0,8),asset=await create('ledger/account_groups',{code:'A'+suffix,name:'Activo',kind:'asset'}),income=await create('ledger/account_groups',{code:'I'+suffix,name:'Ingreso',kind:'income'})
 const ar=await create('ledger/accounts',{code:'AR'+suffix,name:'Clientes',group_id:asset.id,role:'receivable'}),revenue=await create('ledger/accounts',{code:'VEN'+suffix,name:'Ventas',group_id:income.id})
 const customer=await create('customers',{code:'C-'+suffix,name:'Cliente '+suffix,control_account_id:ar.id})
 const currency=(await get('currencies/')).results.find((r:{is_base:boolean})=>r.is_base)
 const periods=(await get('ledger/periods/?page_size=100')).results
 if(!periods.some((r:{start_date:string;end_date:string})=>r.start_date<='2026-12-19'&&r.end_date>='2026-12-21'))await create('ledger/periods',{name:'Diciembre',start_date:'2026-12-01',end_date:'2026-12-31'})
 const draft=await create('sales_invoices',{party_id:customer.id,currency_id:currency.id,document_date:'2026-12-19',due_date:'2026-12-19',reference:'FV-'+suffix,lines:[{account_id:revenue.id,description:'Servicio',quantity:'1',unit_price:'100'}]})
 const posted=await page.request.post(prefix+'sales_invoices/'+draft.id+'/post/',{headers:{...headers,'If-Match':`"${draft.version}"`},data:{}})
 expect(posted.status(),await posted.text()).toBe(200)
 await page.goto(ui+'late_payment_fees/new')
 await page.getByLabel('Referencia',{exact:true}).fill('MOR-'+suffix)
 await page.getByLabel('Fecha',{exact:true}).fill('2026-12-20')
 await page.getByRole('combobox',{name:'Factura de venta',exact:true}).selectOption(draft.id)
 await page.getByRole('combobox',{name:'Cuenta de ingreso',exact:true}).selectOption(revenue.id)
 await page.getByLabel('Importe',{exact:true}).fill('10')
 await page.getByRole('button',{name:'Guardar borrador',exact:true}).click()
 await page.getByRole('link',{name:'MOR-'+suffix,exact:true}).click()
 page.once('dialog',d=>d.accept())
 await page.getByRole('button',{name:'Contabilizar',exact:true}).click()
 await expect(page.getByText('Contabilizado',{exact:true})).toBeVisible()
 expect(Number((await get('sales_invoices/'+draft.id+'/')).outstanding)).toBe(110)
 await page.goto(ui+'sales_invoices/'+draft.id)
 await expect(page.getByText('Recargos por mora',{exact:true}).last()).toBeVisible()
 await scan()
 await page.screenshot({path:'../var/phase8-charges-browser.png'})
 await page.setViewportSize({width:320,height:800})
 expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(321)
 await scan()
})
