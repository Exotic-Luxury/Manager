import AxeBuilder from '@axe-core/playwright'
import { expect,test } from '@playwright/test'

test('nómina y saldo del empleado',async({page})=>{
 test.setTimeout(90000)
 test.skip(!process.env.E2E_PAYROLL_USER||!process.env.E2E_PAYROLL_PASSWORD,'Requiere empresa de ensayo')
 await page.goto('/')
 await page.getByLabel('Usuario',{exact:true}).fill(process.env.E2E_PAYROLL_USER!)
 await page.getByLabel('Contraseña',{exact:true}).fill(process.env.E2E_PAYROLL_PASSWORD!)
 await page.getByRole('button',{name:'Ingresar',exact:true}).click()
 const guide=page.locator('dialog.guide-dialog[open]'),company=page.getByRole('link',{name:/ExoticManager · Nómina fase 8/})
 await expect(guide.or(company).first()).toBeVisible()
 if(await guide.isVisible())await guide.getByRole('button',{name:'Omitir guía'}).click()
 await company.click()
 const business=page.url().match(/businesses\/([^/]+)/)?.[1],csrf=(await page.context().cookies()).find(cookie=>cookie.name==='csrftoken')?.value
 if(!business||!csrf)throw new Error('Empresa de prueba no disponible')
 const prefix='/api/v1/businesses/'+business+'/',ui='/businesses/'+business+'/'
 const headers={'X-CSRFToken':csrf,Origin:new URL(page.url()).origin}
 const create=async(resource:string,data:Record<string,unknown>)=>{const r=await page.request.post(prefix+resource+'/',{headers,data});expect(r.status(),await r.text()).toBe(201);return r.json()}
 const get=async(path:string)=>{const r=await page.request.get(prefix+path);expect(r.status(),await r.text()).toBe(200);return r.json()}
 const scan=async()=>expect((await new AxeBuilder({page}).withTags(['wcag2a','wcag2aa','wcag21a','wcag21aa','wcag22aa']).analyze()).violations).toEqual([])
 const suffix=crypto.randomUUID().slice(0,8)
 const expense=await create('ledger/account_groups',{code:'E'+suffix,name:'Gasto',kind:'expense'}),liability=await create('ledger/account_groups',{code:'L'+suffix,name:'Pasivo',kind:'liability'})
 const control=await create('ledger/accounts',{code:'EMP'+suffix,name:'Empleados por pagar',group_id:liability.id})
 const cost=await create('ledger/accounts',{code:'NOM'+suffix,name:'Gastos de nómina',group_id:expense.id})
 const base=(await get('currencies/')).results.find((r:{is_base:boolean})=>r.is_base)
 const employee=await create('employees',{code:'E-'+suffix,name:'Empleado '+suffix,currency_id:base.id,control_account_id:control.id})
 const earning=await create('payslips/items',{name:'Salario '+suffix,kind:'earning',expense_account_id:cost.id})
 const periods=(await get('ledger/periods/?page_size=100')).results
 if(!periods.some((row:{start_date:string;end_date:string})=>row.start_date<='2026-12-19'&&row.end_date>='2026-12-19'))await create('ledger/periods',{name:'Diciembre',start_date:'2026-12-01',end_date:'2026-12-31'})
 await page.goto(ui+'payslips/new?tab=documents')
 await page.getByLabel('Referencia',{exact:true}).fill('NOM-'+suffix)
 await page.getByLabel('Fecha',{exact:true}).fill('2026-12-19')
 await page.getByLabel('Inicio del período',{exact:true}).fill('2026-12-01')
 await page.getByLabel('Fin del período',{exact:true}).fill('2026-12-19')
 await page.getByRole('combobox',{name:'Empleado',exact:true}).selectOption(employee.id)
 await page.getByRole('combobox',{name:'Concepto 1',exact:true}).selectOption(earning.id)
 await page.getByLabel('Precio unitario 1',{exact:true}).fill('900')
 await scan()
 await page.getByRole('button',{name:'Guardar borrador',exact:true}).click()
 await page.getByRole('link',{name:'NOM-'+suffix,exact:true}).click()
 page.once('dialog',dialog=>dialog.accept())
 await page.getByRole('button',{name:'Contabilizar',exact:true}).click()
 await expect(page.getByText('Contabilizado',{exact:true})).toBeVisible()
 expect(Number((await get('employees/'+employee.id+'/')).outstanding)).toBe(900)
 await page.goto(ui+'employees')
 await expect(page.getByText('Empleado '+suffix,{exact:true})).toBeVisible()
 await scan()
 await page.screenshot({path:'../var/phase8-payroll-browser.png'})
 await page.setViewportSize({width:320,height:800})
 expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(321)
 await scan()
})
