import AxeBuilder from '@axe-core/playwright'
import { expect, test, type Page } from '@playwright/test'

const username = process.env.E2E_AUDIT_USER
const password = process.env.E2E_AUDIT_PASSWORD
const business = process.env.E2E_AUDIT_BUSINESS
const tags = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa']
test.use({actionTimeout:15000})

async function signIn(page: Page, businessId = business) {
  await page.goto('/')
  await page.getByLabel('Usuario', {exact:true}).fill(username!)
  await page.getByLabel('Contraseña', {exact:true}).fill(password!)
  await page.getByRole('button', {name:'Ingresar',exact:true}).click()
  const company = page.locator(`a[href="/businesses/${businessId}/summary"]`)
  await expect(company).toBeVisible()
  const guide = page.locator('dialog.guide-dialog[open]')
  if (await guide.isVisible()) await guide.getByRole('button', {name:'Omitir guía'}).click()
  await company.click()
  return `/businesses/${businessId}/`
}

async function settle(page: Page) {
  await expect(page.locator('main')).toBeVisible()
  await expect(page.locator('main .loading:visible')).toHaveCount(0)
  await expect(page.locator('main [role="alert"]')).toHaveCount(0)
}

async function scan(page: Page) {
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(page.viewportSize()!.width + 1)
  expect((await new AxeBuilder({page}).withTags(tags).analyze()).violations).toEqual([])
}

test('alta de empresa, cancelación y selección de la empresa creada', async ({page}) => {
  test.skip(!username || !password || !business, 'Requiere administrador de auditoría.')
  await signIn(page)
  await page.goto('/')
  const create=page.getByRole('button',{name:'Nueva empresa',exact:true})
  await create.click()
  await expect(page.getByLabel('Nombre de la empresa',{exact:true})).toBeVisible()
  await page.getByRole('button',{name:'Cancelar',exact:true}).click()
  await expect(page.getByLabel('Nombre de la empresa',{exact:true})).toHaveCount(0)
  await create.click()
  const name='ExoticManager · Alta QA '+crypto.randomUUID().slice(0,8)
  await page.getByLabel('Nombre de la empresa',{exact:true}).fill(name)
  await page.getByLabel('Moneda base',{exact:true}).fill('COP')
  await page.getByRole('button',{name:'Crear empresa',exact:true}).click()
  await expect(page.getByRole('heading',{name:'Resumen',exact:true})).toBeVisible()
  await expect(page.getByLabel('Empresa',{exact:true}).getByRole('option',{name,exact:true})).toHaveCount(1)
  const list=await page.request.get('/api/v1/businesses/')
  expect((await list.json()).filter((row:{name:string})=>row.name===name)).toHaveLength(1)
})

test('tablas desplazables, formularios estrechos y navegación al comienzo de cada módulo', async ({page}) => {
  test.setTimeout(120000)
  test.skip(!username || !password || !business, 'Requiere empresa aislada de auditoría.')
  const base = await signIn(page)
  await page.goto(base+'customers')
  await settle(page)
  await page.setViewportSize({width:320,height:800})
  const table = page.getByRole('region', {name:'Clientes',exact:true})
  await expect(table).toBeVisible()
  await table.focus()
  await expect(table).toBeFocused()
  await page.keyboard.press('ArrowRight')
  await expect.poll(() => table.evaluate(element => element.scrollLeft)).toBeGreaterThan(0)
  await scan(page)

  for (const resource of ['payments','receipts','opening_balances']) {
    await page.goto(base+resource+'/new')
    await settle(page)
    if (resource === 'opening_balances') {
      await page.getByRole('button',{name:'Agregar producto',exact:true}).click()
      await expect(page.getByLabel('Producto inicial 1',{exact:true})).toBeVisible()
      await page.getByRole('button',{name:'Agregar almacén',exact:true}).click()
      await expect(page.getByLabel('Almacén inicial 1.1',{exact:true})).toBeVisible()
      await scan(page)
      await page.getByRole('button',{name:'Eliminar producto inicial 1',exact:true}).click()
    } else {
      await page.getByRole('button',{name:'Agregar asignación',exact:true}).click()
      await expect(page.getByLabel('Factura 1',{exact:true})).toBeVisible()
      await page.getByRole('button',{name:'Agregar línea',exact:true}).click()
      await scan(page)
      await page.getByRole('button',{name:'Eliminar asignación 1',exact:true}).click()
      await page.getByRole('button',{name:'Eliminar línea 1',exact:true}).click()
    }
    await scan(page)
  }
  await page.setViewportSize({width:1280,height:800})
  await page.goto(base+'summary')
  await settle(page)
  await page.evaluate(() => window.scrollTo(0,document.documentElement.scrollHeight))
  await page.getByRole('navigation',{name:'Menú principal'}).getByRole('link',{name:'Clientes',exact:true}).click()
  await expect(page.getByRole('heading',{name:'Clientes',exact:true})).toBeVisible()
  expect(await page.evaluate(() => window.scrollY)).toBe(0)
})

test('catálogos, monedas, impuesto, preferencias, extensiones y datos de eventos', async ({page}) => {
  test.setTimeout(180000)
  test.skip(!username || !password || !business, 'Requiere empresa aislada de auditoría.')
  const base = await signIn(page)
  const main = page.locator('main')
  const api = `/api/v1/businesses/${business}/`
  const token = crypto.randomUUID().slice(0,8)
  const csrf = (await page.context().cookies()).find(cookie=>cookie.name==='csrftoken')?.value
  const headers = {'X-CSRFToken':csrf!, Origin:new URL(page.url()).origin}
  const list = async (resource:string) => {
    const result = await page.request.get(api+resource+'/?page_size=100')
    expect(result.status(),await result.text()).toBe(200)
    return (await result.json()).results
  }
  const open = async(resource:string, action:string) => {
    await page.goto(base+resource)
    await settle(page)
    await main.getByRole('link',{name:action,exact:true}).click()
    await expect(main.locator('form.form-panel')).toBeVisible()
  }
  const save = async() => {
    await main.getByRole('button',{name:'Guardar',exact:true}).click()
    await expect(main.locator('form.form-panel')).toHaveCount(0)
    await settle(page)
  }
  for (const item of [
    {resource:'suppliers',action:'Crear proveedor',codeLabel:'Código'},
    {resource:'divisions',action:'Crear división',codeLabel:'Código'},
    {resource:'non_inventory_items',action:'Crear producto o servicio',codeLabel:'Código'},
    {resource:'inventory_items?tab=items',action:'Crear producto',codeLabel:'Código de artículo'},
  ]) {
    await open(item.resource,item.action)
    const code='QA-'+token
    const name='Registro '+token
    await main.getByLabel(item.codeLabel,{exact:true}).fill(code)
    await main.getByLabel('Nombre',{exact:true}).fill(name)
    await save()
    await expect(main.getByRole('cell',{name,exact:true})).toBeVisible()
    await main.getByRole('link',{name:'Abrir '+name,exact:true}).click()
    await main.getByLabel('Nombre',{exact:true}).fill('Actualizado '+token)
    await save()
    await expect(main.getByRole('cell',{name:'Actualizado '+token,exact:true})).toBeVisible()
  }
  const currency = (await list('currencies')).find((row:{is_base:boolean})=>row.is_base)
  await open('currencies?tab=currencies','Crear moneda')
  await main.getByLabel('Moneda',{exact:true}).selectOption('USD')
  await save()
  const dollar = (await list('currencies')).find((row:{currency_code:string})=>row.currency_code==='USD')
  expect(dollar).toBeTruthy()
  await open('currencies?tab=rates','Crear tasa de cambio')
  await main.getByLabel('Moneda extranjera',{exact:true}).selectOption(dollar.id)
  await main.getByLabel('Vigencia',{exact:true}).fill('2026-12-22')
  await main.getByLabel('Tasa a moneda base',{exact:true}).fill('4100')
  await save()
  await expect(main.getByText('4100',{exact:true})).toBeVisible()

  await open('taxes?tab=codes','Crear código de impuesto')
  const taxCode = 'T-'+token
  await main.getByLabel('Código',{exact:true}).fill(taxCode)
  await main.getByLabel('Nombre',{exact:true}).fill('Exento '+token)
  await save()
  const tax = (await list('taxes/codes')).find((row:{code:string})=>row.code===taxCode)
  await open('taxes?tab=rates','Publicar tarifa')
  await main.getByLabel('Código de impuesto',{exact:true}).selectOption(tax.id)
  await main.getByLabel('Vigente desde',{exact:true}).fill('2026-12-22')
  await main.getByRole('combobox',{name:'Modalidad',exact:true}).selectOption('zero')
  page.once('dialog', dialog=>dialog.accept())
  await main.getByRole('button',{name:'Publicar tarifa',exact:true}).click()
  await expect(main.getByRole('link',{name:'Exento '+token,exact:true})).toBeVisible()
  await page.goto(base+'taxes?tab=calculate')
  await main.getByLabel('Código de impuesto',{exact:true}).selectOption(tax.id)
  await main.getByLabel('Moneda',{exact:true}).selectOption(currency.id)
  await main.getByLabel('Fecha',{exact:true}).fill('2026-12-22')
  await main.getByLabel('Importe',{exact:true}).fill('150')
  await main.getByRole('button',{name:'Calcular',exact:true}).click()
  await expect(main.getByRole('heading',{name:'Resultado · COP'})).toBeVisible()

  await page.goto(base+'business_settings')
  await main.getByRole('link',{name:/Abrir /}).click()
  await main.getByLabel('Razón social',{exact:true}).fill('Negocio de ensayo '+token)
  await save()
  await main.getByRole('link',{name:/Abrir /}).click()
  await expect(main.getByLabel('Razón social',{exact:true})).toHaveValue('Negocio de ensayo '+token)

  for (const item of [
    {route:'document_templates?tab=templates',action:'Crear plantilla documental',field:'Título impreso'},
    {route:'document_templates?tab=footers',action:'Crear pie de página',field:'Contenido'},
    {route:'emails?tab=templates',action:'Crear plantilla de correo',field:'Asunto'},
  ]) {
    await open(item.route,item.action)
    await main.getByLabel('Nombre',{exact:true}).fill('Plantilla '+token)
    await main.getByLabel(item.field,{exact:true}).fill('Documento '+token)
    await save()
    await expect(main.getByRole('cell',{name:'Plantilla '+token,exact:true})).toBeVisible()
  }

  await open('extensions?tab=extensions','Crear extensión')
  await main.getByLabel('Código',{exact:true}).fill('EXT-'+token)
  await main.getByLabel('Nombre',{exact:true}).fill('Extensión '+token)
  await save()
  const extension = (await list('extensions')).find((row:{code:string})=>row.code==='EXT-'+token)
  await open('extensions?tab=configuration','Crear configuración')
  await main.getByLabel('Extensión',{exact:true}).selectOption(extension.id)
  const json = main.getByRole('textbox',{name:'Configuración JSON (snake_case)',exact:true})
  await json.fill('{')
  await main.getByRole('button',{name:'Guardar',exact:true}).click()
  await expect(main.getByRole('alert')).toContainText('La configuración JSON no es válida')
  await json.fill('{"qa_value":"'+token+'"}')
  await save()
  const configurations = await list('extensions/configurations')
  expect(configurations.some((row:{extension_id:string,manifest:{qa_value?:string}})=>row.extension_id===extension.id&&row.manifest.qa_value===token)).toBeTruthy()

  for (let i=0;i<27;i++) {
    const result = await page.request.post(api+'customers/',{headers,data:{name:`Cliente ${token} ${i}`,code:`E-${token}-${i}`}})
    expect(result.status(),await result.text()).toBe(201)
  }
  await page.goto(base+'integrations?tab=events')
  const button=main.getByRole('button',{name:'Ver datos',exact:true}).first()
  await expect(button).toBeVisible()
  await button.click()
  const dialog=page.getByRole('dialog')
  await expect(dialog).toBeVisible()
  await expect(dialog.getByRole('region',{name:'Datos JSON del evento'})).toBeVisible()
  await scan(page)
  await page.keyboard.press('Escape')
  await expect(dialog).toHaveCount(0)
  await expect(button).toBeFocused()
})

test('formularios contables especializados y catálogos operativos', async ({page}) => {
  test.setTimeout(240000)
  const businessId=process.env.E2E_AUDIT_SPECIALIZED_BUSINESS
  test.skip(!username||!password||!businessId,'Requiere empresa independiente de ensayo contable.')
  const base=await signIn(page,businessId)
  const main=page.locator('main')
  const prefix=`/api/v1/businesses/${businessId}/`
  const csrf=(await page.context().cookies()).find(cookie=>cookie.name==='csrftoken')?.value
  const headers={'X-CSRFToken':csrf!,Origin:new URL(page.url()).origin}
  const token=crypto.randomUUID().slice(0,8)
  const create=async(resource:string,data:Record<string,unknown>)=>{
    const response=await page.request.post(prefix+resource+'/',{headers,data})
    expect(response.status(),await response.text()).toBe(201)
    return response.json()
  }
  const get=async(resource:string)=>{
    const response=await page.request.get(prefix+resource)
    expect(response.status(),await response.text()).toBe(200)
    return response.json()
  }
  async function fill(fields:Record<string,string>) {
    await expect(main.locator('form').first()).toBeVisible()
    for (const [label,value] of Object.entries(fields)) {
      const select=main.getByRole('combobox',{name:label,exact:true})
      const textbox=main.getByRole('textbox',{name:label,exact:true})
      const input=await select.count()?select:await textbox.count()?textbox:main.getByLabel(label,{exact:true})
      await expect(input).toBeVisible()
      if (await input.evaluate(e=>e.tagName==='SELECT')) await input.selectOption(value)
      else await input.fill(value)
    }
  }
  async function catalog(route:string,resource:string,fields:Record<string,string>,name:string) {
    await page.goto(base+route)
    await fill(fields)
    await main.getByRole('button',{name:'Guardar',exact:true}).click()
    await expect(main.locator('form.form-panel')).toHaveCount(0)
    await settle(page)
    const result=await get(resource+'/?page_size=100')
    const row=result.results.find((r:{name?:string})=>r.name===name)
    expect(row,resource).toBeTruthy()
    return row
  }
  async function document(route:string,resource:string,reference:string,fields:Record<string,string>,date='2026-12-20') {
    await page.goto(base+route)
    await fill({'Referencia':reference,'Fecha':date,...fields})
    await main.getByRole('button',{name:'Guardar borrador',exact:true}).click()
    await main.getByRole('link',{name:reference,exact:true}).click()
    page.once('dialog',dialog=>dialog.accept())
    await main.getByRole('button',{name:'Contabilizar',exact:true}).click()
    await expect(main.getByText('Contabilizado',{exact:true})).toBeVisible()
    const result=await get(resource+'/?page_size=100')
    const row=result.results.find((r:{reference:string})=>r.reference===reference)
    expect(row.status,resource).toBe('posted')
    return row
  }
  const groups:Record<string,string>={}
  for(const kind of ['asset','liability','equity','income','expense']) {
    groups[kind]=(await create('ledger/account_groups',{code:kind+'-'+token,name:kind,kind})).id
  }
  async function account(name:string,kind:string,role='general') {
    return (await create('ledger/accounts',{name,code:name+'-'+token,group_id:groups[kind],role})).id as string
  }
  const baseCurrency=(await get('currencies/')).results.find((r:{is_base:boolean})=>r.is_base).id
  const bankLedger=await account('Banco','asset','bank_cash')
  const capitalLedger=await account('Capital','equity')
  const expense=await account('Gastos','expense')
  const revenue=await account('Ingresos','income')
  const liability=await account('Personal','liability')
  const receivable=await account('Clientes','asset','receivable')
  const payable=await account('Proveedores','liability','payable')
  const taxPending=await account('Retención pendiente','asset','tax')
  const taxRecognized=await account('Retención certificada','asset','tax')
  const accrued=await account('Tiempo por facturar','asset')
  const cost=await account('Costo intangible','asset')
  const accumulated=await account('Amortización acumulada','asset')
  const specialLedger=await account('Cuenta especial','asset')
  const customer=await create('customers',{name:'Cliente '+token,code:'C-'+token,control_account_id:receivable})
  const supplier=await create('suppliers',{name:'Proveedor '+token,code:'P-'+token,control_account_id:payable})
  const service=await create('non_inventory_items',{name:'Servicio '+token,code:'S-'+token,purchase_price:'25',purchase_account_id:expense,sales_account_id:revenue})
  const item=await create('inventory_items',{name:'Producto '+token,item_code:'I-'+token})
  await create('ledger/periods',{name:'Diciembre',start_date:'2026-12-01',end_date:'2026-12-31'})

  const bank=await catalog('bank_and_cash_accounts/new?tab=accounts','bank_and_cash_accounts',{
    'Código':'BAN-'+token,'Nombre':'Banco '+token,'Cuenta contable':bankLedger,'Moneda':baseCurrency,
  },'Banco '+token)
  await catalog('inventory_locations/new?tab=locations','inventory_locations',{
    'Código':'AL-'+token,'Nombre':'Almacén '+token,
  },'Almacén '+token)
  const kit=await catalog('inventory_kits/new?tab=kits','inventory_kits',{
    'Código de artículo':'K-'+token,'Nombre':'Kit '+token,'Precio de venta':'100','Cuenta de ingresos':revenue,
  },'Kit '+token)
  await page.goto(base+'inventory_kits/new?tab=components')
  await fill({'Kit':kit.id,'Producto':item.id,'Unidades por kit':'2'})
  await main.getByRole('button',{name:'Guardar',exact:true}).click()
  await expect(main.getByRole('cell',{name:'Kit '+token,exact:true})).toBeVisible()
  await catalog('custom_fields/new','custom_fields/definitions',{
    'Código':'qa_'+token,'Nombre':'Campo '+token,'Módulo':'customers','Tipo':'text',
  },'Campo '+token)

  const employee=await catalog('employees/new?tab=register','employees',{
    'Código':'EMP-'+token,'Nombre':'Empleado '+token,'Moneda':baseCurrency,'Cuenta de control':liability,
  },'Empleado '+token)
  const payer=await catalog('expense_claims/new?tab=payers','expense_claims/payers',{
    'Código':'G-'+token,'Nombre':'Acreedor '+token,'Moneda':baseCurrency,'Cuenta de control':liability,
  },'Acreedor '+token)
  await document('expense_claims/new?tab=documents','expense_claims','GASTO-'+token,{
    'Acreedor (opcional)':payer.id,'Cuenta 1':expense,'Precio unitario 1':'80',
  })
  await document('expense_claims/new?tab=reimbursements','expense_claims/reimbursements','REEM-'+token,{
    'Acreedor':payer.id,'Banco o caja':bank.id,'Importe':'80',
  },'2026-12-21')
  expect(Number((await get('expense_claims/payers/'+payer.id+'/')).outstanding)).toBe(0)
  const earning=await catalog('payslips/new?tab=items','payslips/items',{
    'Nombre':'Salario '+token,'Tipo':'earning','Cuenta de gasto':expense,
  },'Salario '+token)
  await document('payslips/new?tab=documents','payslips','NOM-'+token,{
    'Empleado':employee.id,'Inicio del período':'2026-12-01','Fin del período':'2026-12-20','Concepto 1':earning.id,'Precio unitario 1':'50',
  })
  await document('employees/new?tab=payments','employees/payments','EMP-PAGO-'+token,{
    'Empleado':employee.id,'Banco o caja':bank.id,'Importe':'50',
  },'2026-12-21')
  expect(Number((await get('employees/'+employee.id+'/')).outstanding)).toBe(0)

  const intangible=await catalog('intangible_assets/new?tab=register','intangible_assets',{
    'Código':'INT-'+token,'Nombre':'Licencia '+token,'Cuenta de costo':cost,'Cuenta acumulada':accumulated,'Cuenta de gasto':expense,
    'Cuenta de ganancia o pérdida':expense,'Método':'straight_line','Tasa anual %':'25',
  },'Licencia '+token)
  await document('intangible_assets/new?tab=acquisitions','intangible_assets/acquisitions','INT-ADQ-'+token,{
    'Activo':intangible.id,'Contrapartida':capitalLedger,'Costo base':'600',
  },'2026-12-19')
  await document('amortization_entries/new','amortization_entries','AMO-'+token,{
    'Activo 1':intangible.id,'Importe base 1':'100',
  })
  expect(Number((await get('intangible_assets/'+intangible.id+'/')).carrying_base)).toBe(500)
  const reverse=main.getByRole('button',{name:'Revertir movimiento',exact:true})
  await reverse.click()
  await expect(page.getByRole('dialog',{name:'Revertir movimiento'})).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(reverse).toBeFocused()

  const capital=await catalog('capital_accounts/new?tab=register','capital_accounts',{
    'Código':'SOC-'+token,'Nombre':'Socio '+token,'Moneda':baseCurrency,'Cuenta de control':capitalLedger,
  },'Socio '+token)
  const category=await catalog('capital_accounts/new?tab=subaccounts','capital_accounts/subaccounts',{'Nombre':'Aportes '+token},'Aportes '+token)
  await document('capital_accounts/new?tab=transactions','capital_accounts/transactions','CAP-'+token,{
    'Cuenta':capital.id,'Categoría':category.id,'Sentido':'credit','Importe':'300','Contrapartida':bankLedger,
  })
  expect(Number((await get('capital_accounts/'+capital.id+'/')).balance_base)).toBe(-300)
  const special=await catalog('special_accounts/new?tab=register','special_accounts',{
    'Código':'ESP-'+token,'Nombre':'Préstamo '+token,'Moneda':baseCurrency,'Cuenta de control':specialLedger,
  },'Préstamo '+token)
  await document('special_accounts/new?tab=transactions','special_accounts/transactions','ESP-'+token,{
    'Cuenta':special.id,'Sentido':'debit','Importe':'100','Contrapartida':bankLedger,
  })
  expect(Number((await get('special_accounts/'+special.id+'/')).balance_base)).toBe(100)

  const invoice=await create('sales_invoices',{reference:'F-RET-'+token,party_id:customer.id,currency_id:baseCurrency,
    document_date:'2026-12-19',due_date:'2026-12-19',withholding_amount:'20',withholding_account_id:taxPending,
    lines:[{account_id:revenue,description:'Servicio',quantity:'1',unit_price:'200'}]})
  const posted=await page.request.post(prefix+`sales_invoices/${invoice.id}/post/`,{headers:{...headers,'If-Match':`"${invoice.version}"`},data:{}})
  expect(posted.status(),await posted.text()).toBe(200)
  await document('withholding_tax_receipts/new','withholding_tax_receipts','RET-'+token,{
    'Cliente':customer.id,'Moneda':baseCurrency,'Retención pendiente':taxPending,'Retención certificada':taxRecognized,'Importe certificado':'12',
  })
  const time=await document('billable_time/new?tab=entries','billable_time','TF-'+token,{
    'Cliente':customer.id,'Moneda':baseCurrency,'Horas':'2','Minutos':'30','Tarifa por hora':'40','Tiempo por facturar':accrued,'Ingreso devengado':revenue,
  },'2026-12-19')
  await document('billable_time/new?tab=settlements','billable_time/settlements','TFL-'+token,{
    'Registro de tiempo':time.id,'Resultado':'invoice','Factura (si corresponde)':invoice.id,
  },'2026-12-21')
  expect((await get('billable_time/'+time.id+'/')).billing_status).toBe('invoice')

  await page.goto(base+'purchase_quotes/new')
  const quoteRef='PC-'+token
  await fill({'Referencia':quoteRef,'Fecha':'2026-12-20','Proveedor':supplier.id,'Moneda':baseCurrency,'Producto o servicio 1':service.id,'Cantidad 1':'2','Precio unitario 1':'25'})
  await main.getByRole('button',{name:'Guardar borrador',exact:true}).click()
  await expect(main.getByRole('heading',{name:quoteRef,exact:true})).toBeVisible()
  page.once('dialog',dialog=>dialog.accept())
  await main.getByRole('button',{name:'Emitir cotización',exact:true}).click()
  await expect(main.getByRole('link',{name:'Crear orden de compra',exact:true})).toBeVisible()
  expect((await get('ledger/trial_balance/')).balanced).toBe(true)
})
