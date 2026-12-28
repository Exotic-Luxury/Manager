import AxeBuilder from '@axe-core/playwright'
import { expect, test } from '@playwright/test'

test('registro, adquisición y depreciación del activo', async ({page}) => {
  test.setTimeout(90000)
  test.skip(!process.env.E2E_ASSETS_USER || !process.env.E2E_ASSETS_PASSWORD, 'Requiere empresa de ensayo')
  await page.goto('/')
  await page.getByLabel('Usuario',{exact:true}).fill(process.env.E2E_ASSETS_USER!)
  await page.getByLabel('Contraseña',{exact:true}).fill(process.env.E2E_ASSETS_PASSWORD!)
  await page.getByRole('button',{name:'Ingresar',exact:true}).click()
  const guide=page.locator('dialog.guide-dialog[open]'),company=page.getByRole('link',{name:/ExoticManager · Activos fase 8/})
  await expect(guide.or(company).first()).toBeVisible()
  if(await guide.isVisible())await guide.getByRole('button',{name:'Omitir guía'}).click()
  await company.click()
  const business=page.url().match(/businesses\/([^/]+)/)?.[1]
  const csrf=(await page.context().cookies()).find(cookie=>cookie.name==='csrftoken')?.value
  if(!business||!csrf)throw new Error('Empresa de prueba no disponible')
  const prefix='/api/v1/businesses/'+business+'/',ui='/businesses/'+business+'/'
  const headers={'X-CSRFToken':csrf,Origin:new URL(page.url()).origin}
  const create=async(resource:string,data:Record<string,unknown>)=>{const r=await page.request.post(prefix+resource+'/',{headers,data});expect(r.status(),await r.text()).toBe(201);return r.json()}
  const get=async(path:string)=>{const r=await page.request.get(prefix+path);expect(r.status(),await r.text()).toBe(200);return r.json()}
  const scan=async()=>{expect((await new AxeBuilder({page}).withTags(['wcag2a','wcag2aa','wcag21a','wcag21aa','wcag22aa']).analyze()).violations).toEqual([])}
  const suffix=crypto.randomUUID().slice(0,8)
  const asset=await create('ledger/account_groups',{code:'A'+suffix,name:'Activo',kind:'asset'})
  const expense=await create('ledger/account_groups',{code:'E'+suffix,name:'Gasto',kind:'expense'})
  const equity=await create('ledger/account_groups',{code:'Q'+suffix,name:'Patrimonio',kind:'equity'})
  const account=async(code:string,group_id:string)=>create('ledger/accounts',{code:code+suffix,name:code,group_id})
  const cost=await account('Costo',asset.id),accum=await account('Acumulado',asset.id),dep=await account('Depreciación',expense.id),loss=await account('Pérdida',expense.id),capital=await account('Capital',equity.id)
  const fixed=await create('fixed_assets',{item_code:'AF-'+suffix,name:'Máquina '+suffix,cost_account_id:cost.id,accumulated_account_id:accum.id,expense_account_id:dep.id,disposal_account_id:loss.id,annual_rate:'20'})
  const periods=(await get('ledger/periods/?page_size=100')).results
  if(!periods.some((r:{start_date:string;end_date:string})=>r.start_date<='2026-12-19'&&r.end_date>='2026-12-21'))await create('ledger/periods',{name:'Diciembre',start_date:'2026-12-01',end_date:'2026-12-31'})
  await page.goto(ui+'fixed_assets/new?tab=acquisitions')
  await page.getByLabel('Referencia',{exact:true}).fill('AF-ADQ-'+suffix)
  await page.getByLabel('Fecha',{exact:true}).fill('2026-12-19')
  await page.getByRole('combobox',{name:'Activo',exact:true}).selectOption(fixed.id)
  await page.getByRole('combobox',{name:'Contrapartida',exact:true}).selectOption(capital.id)
  await page.getByLabel('Costo base',{exact:true}).fill('1000')
  await page.getByRole('button',{name:'Guardar borrador',exact:true}).click()
  await page.getByRole('link',{name:'AF-ADQ-'+suffix,exact:true}).click()
  page.once('dialog',d=>d.accept())
  await page.getByRole('button',{name:'Contabilizar',exact:true}).click()
  await expect(page.getByText('Contabilizado',{exact:true})).toBeVisible()
  await page.goto(ui+'depreciation_entries/new')
  await page.getByLabel('Referencia',{exact:true}).fill('AF-DEP-'+suffix)
  await page.getByLabel('Fecha',{exact:true}).fill('2026-12-20')
  await page.getByRole('combobox',{name:'Activo 1',exact:true}).selectOption(fixed.id)
  await page.getByLabel('Importe base 1',{exact:true}).fill('200')
  await page.getByRole('button',{name:'Guardar borrador',exact:true}).click()
  await page.getByRole('link',{name:'AF-DEP-'+suffix,exact:true}).click()
  page.once('dialog',d=>d.accept())
  await page.getByRole('button',{name:'Contabilizar',exact:true}).click()
  await expect(page.getByText('Contabilizado',{exact:true})).toBeVisible()
  const balance=await get('fixed_assets/'+fixed.id+'/')
  expect(Number(balance.carrying_base)).toBe(800)
  expect(Number(balance.accumulated_base)).toBe(200)
  await page.goto(ui+'fixed_assets/'+fixed.id)
  await expect(page.getByText('Valor en libros',{exact:true}).first()).toBeVisible()
  await scan()
  await page.screenshot({path:'../var/phase8-assets-browser.png'})
  await page.setViewportSize({width:320,height:800})
  expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(321)
  await scan()
})
