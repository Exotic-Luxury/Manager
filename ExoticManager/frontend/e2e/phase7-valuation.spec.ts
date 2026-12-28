import AxeBuilder from '@axe-core/playwright'
import { expect, test } from '@playwright/test'
import { readFile, writeFile } from 'node:fs/promises'

const returns = process.env.E2E_VALUATION_METHOD === 'returns'
const combined = process.env.E2E_VALUATION_METHOD === 'combined' || returns
const fifo = process.env.E2E_VALUATION_METHOD === 'fifo' || combined
const manual = process.env.E2E_VALUATION_METHOD === 'manual'
const evidence = returns ? 'phase7-returns' : combined ? 'phase7-invoice-physical' : fifo ? 'phase7-fifo' : manual ? 'phase7-manual' : 'phase7-valuation'

test('valoración, costo de ventas y baja conciliados con ManagerServer', async ({ page }) => {
  test.setTimeout(120000)
  test.skip(!process.env.E2E_VALUATION_USER || !process.env.E2E_VALUATION_PASSWORD, 'Requiere empresa sintética de valoración.')
  const source = JSON.parse(await readFile(`../var/${evidence}-manager/manager-valuation-summary.json`, 'utf8'))
  await page.goto('/')
  await page.getByLabel('Usuario', { exact: true }).fill(process.env.E2E_VALUATION_USER!)
  await page.getByLabel('Contraseña', { exact: true }).fill(process.env.E2E_VALUATION_PASSWORD!)
  await page.getByRole('button', { name: 'Ingresar', exact: true }).click()
  const guide = page.locator('dialog.guide-dialog[open]')
  const companyLink = page.getByRole('link', { name: returns ? /ExoticManager · Devoluciones fase 7/ : combined ? /ExoticManager · Factura física fase 7/ : fifo ? /ExoticManager · FIFO fase 7/ : manual ? /ExoticManager · Costo manual fase 7/ : /ExoticManager · Valoración fase 7/ })
  await expect(guide.or(companyLink).first()).toBeVisible()
  if (await guide.isVisible()) await guide.getByRole('button', { name: 'Omitir guía' }).click()
  await companyLink.click()
  const business = page.url().match(/businesses\/([^/]+)/)?.[1]
  const csrf = (await page.context().cookies()).find(cookie => cookie.name === 'csrftoken')?.value
  if (!business || !csrf) throw new Error('Empresa de valoración no disponible')
  const prefix = '/api/v1/businesses/' + business + '/', ui = '/businesses/' + business + '/'
  const headers = { 'X-CSRFToken': csrf, Origin: new URL(page.url()).origin }
  const create = async (resource: string, data: Record<string, unknown>) => {
    const r = await page.request.post(prefix + resource + '/', { data, headers })
    expect(r.status(), await r.text()).toBe(201)
    return r.json()
  }
  const action = async(resource: string, doc: {id:string;version:number}, verb: string, data: Record<string, unknown> = {}) => {
    const r = await page.request.post(prefix + resource + '/' + doc.id + '/' + verb + '/', {
      headers: {...headers, 'If-Match': '"' + doc.version + '"'}, data,
    })
    expect(r.status(), await r.text()).toBe(200)
    return r.json()
  }
  const get = async (resource: string) => {
    const r = await page.request.get(prefix + resource)
    expect(r.status(), await r.text()).toBe(200)
    return r.json()
  }
  const scan = async () => {
    await page.evaluate(()=>window.scrollTo(0,0))
    const result = await new AxeBuilder({ page }).withTags(['wcag2a','wcag2aa','wcag21a','wcag21aa','wcag22aa']).analyze()
    expect(result.violations).toEqual([])
  }
  const suffix = crypto.randomUUID().slice(0,8), itemCode = 'SKU-VAL-' + suffix
  const asset = await create('ledger/account_groups', { code: 'A'+suffix,name:'Activo prueba',kind:'asset' })
  const liability = await create('ledger/account_groups', { code: 'L'+suffix,name:'Pasivo prueba',kind:'liability' })
  const income = await create('ledger/account_groups', { code: 'I'+suffix,name:'Ingreso prueba',kind:'income' })
  const expense = await create('ledger/account_groups', { code: 'E'+suffix,name:'Gasto prueba',kind:'expense' })
  const inventory = await create('ledger/accounts', { code:'ST'+suffix,name:'Inventario',role:'inventory',group_id:asset.id })
  const receivable = await create('ledger/accounts', { code:'AR'+suffix,name:'Clientes',role:'receivable',group_id:asset.id })
  const payable = await create('ledger/accounts', { code:'AP'+suffix,name:'Proveedores',role:'payable',group_id:liability.id })
  const revenue = await create('ledger/accounts', { code:'VE'+suffix,name:'Ventas',group_id:income.id })
  const cost = await create('ledger/accounts', { code:'CO'+suffix,name:'Costo de ventas',group_id:expense.id })
  const customer = await create('customers',{code:'C'+suffix,name:'Cliente valoración',control_account_id:receivable.id})
  const supplier = await create('suppliers',{code:'P'+suffix,name:'Proveedor valoración',control_account_id:payable.id})
  const product = await create('inventory_items',{item_code:itemCode,name:'Mercancía '+suffix, valuation_method:fifo?'first_in_first_out':manual?'manual':'weighted_average_cost',
    inventory_account_id:inventory.id,sales_account_id:revenue.id,cost_account_id:cost.id,unit_name:'Unidad'})
  const warehouse = await create('inventory_locations',{code:'AL'+suffix,name:'Principal '+suffix})
  const currency = (await get('currencies/')).results.find((row:{is_base:boolean})=>row.is_base)
  const periods = (await get('ledger/periods/?page_size=100')).results
  if(!periods.some((row:{start_date:string;end_date:string})=>row.start_date<='2026-12-17'&&row.end_date>='2026-12-19'))
    await create('ledger/periods',{name:'Diciembre de valoración',start_date:'2026-12-01',end_date:'2026-12-31'})
  const makeInvoice = async (resource:string, party:string, ref:string, day:string, qty:string, price:string) => action(resource,await create(resource,{
    party_id:party,currency_id:currency.id,reference:ref+suffix,document_date:day,
    ...(combined?{physical_location_id:warehouse.id}:{}),
    lines:[{inventory_item_id:product.id,quantity:qty,unit_price:price}],
  }),'post')
  const firstPurchase = await makeInvoice('purchase_invoices', supplier.id, 'P1-', '2026-12-17','6','10')
  const secondPurchase = await makeInvoice('purchase_invoices', supplier.id, 'P2-', '2026-12-18','4','20')
  if (combined) {
    const receipt=await get('goods_receipts/'+firstPurchase.physical_document_id+'/')
    expect(receipt.invoice_id).toBe(firstPurchase.id)
    await page.goto(ui+'purchase_invoices/'+firstPurchase.id)
    await expect(page.getByRole('link',{name:'Ver movimiento físico'})).toBeVisible()
  } else {
    const receive=await create('goods_receipts',{reference:'GR-'+suffix,document_date:'2026-12-18',party_id:supplier.id,
      location_id:warehouse.id,lines:[{inventory_item_id:product.id,quantity:'10'}]})
    await action('goods_receipts',receive,'confirm')
  }
  if (manual) {
    await page.goto(ui+'inventory_items/'+product.id+'?tab=valuation')
    await page.getByRole('button',{name:'Registrar costo unitario'}).click()
    await page.getByLabel('Fecha efectiva').fill('2026-12-19')
    await page.getByLabel('Costo unitario base').fill('12')
    await scan()
    await page.getByRole('button',{name:'Guardar costo'}).click()
    await expect(page.getByRole('region',{name:'Costos unitarios'}).getByRole('cell',{name:'12',exact:true})).toBeVisible()
  }
  let sale
  if (combined) {
    await page.goto(ui+'sales_invoices/new')
    await page.getByLabel('Referencia',{exact:true}).fill('S1-'+suffix)
    await page.getByLabel('Fecha',{exact:true}).fill('2026-12-19')
    await page.getByRole('combobox',{name:'Cliente',exact:true}).selectOption(customer.id)
    await page.getByRole('combobox',{name:'Moneda',exact:true}).selectOption(currency.id)
    await page.getByRole('combobox',{name:'Producto de inventario 1'}).selectOption(product.id)
    await page.getByLabel('Cantidad 1',{exact:true}).fill('3')
    await page.getByLabel('Precio unitario 1',{exact:true}).fill('35')
    await page.getByRole('combobox',{name:'Almacén de entrega simultánea'}).selectOption(warehouse.id)
    await scan()
    await page.getByRole('button',{name:'Guardar borrador'}).click()
    await expect(page.getByRole('heading',{name:'S1-'+suffix,exact:true})).toBeVisible()
    page.once('dialog',dialog=>dialog.accept())
    await page.getByRole('button',{name:'Contabilizar',exact:true}).click()
    await expect(page.getByRole('link',{name:'Ver movimiento físico'})).toBeVisible()
    sale=await get('sales_invoices/'+page.url().split('/').at(-1)+'/')
  } else sale=await makeInvoice('sales_invoices', customer.id, 'S1-', '2026-12-19','3','35')
  expect(Number(sale.inventory_cost_base)).toBe(-Number(source.cost_of_sales))
  await page.goto(ui+'sales_invoices/'+sale.id)
  await expect(page.getByText('Costo de ventas (moneda base)',{exact:true})).toBeVisible()
  await expect(page.getByRole('link',{name:'Ver costo de ventas'})).toBeVisible()
  if (combined) {
    await page.getByRole('link',{name:'Ver movimiento físico'}).click()
    await expect(page.getByRole('link',{name:'Ver factura'})).toBeVisible()
    await expect(page.getByRole('button',{name:'Revertir movimiento'})).toHaveCount(0)
    await scan()
    await page.screenshot({path:`../var/${evidence}-delivery.png`})
  } else {
    const delivery=await create('delivery_notes',{reference:'DN-'+suffix,document_date:'2026-12-19',party_id:customer.id,
      location_id:warehouse.id,lines:[{inventory_item_id:product.id,quantity:'3'}]})
    await action('delivery_notes',delivery,'confirm')
  }
  await page.goto(ui+'inventory_write_offs/new')
  await page.getByLabel('Referencia',{exact:true}).fill('BI-'+suffix)
  await page.getByLabel('Fecha',{exact:true}).fill('2026-12-19')
  await page.getByRole('combobox',{name:'Almacén',exact:true}).selectOption(warehouse.id)
  await page.getByRole('combobox',{name:'Cuenta de gasto',exact:true}).selectOption(cost.id)
  await page.getByRole('combobox',{name:'Producto 1',exact:true}).selectOption(product.id)
  await page.getByLabel('Cantidad 1',{exact:true}).fill('2')
  await scan()
  await page.getByRole('button',{name:'Guardar borrador'}).click()
  await expect(page.getByRole('heading',{name:'BI-'+suffix,exact:true})).toBeVisible()
  page.once('dialog',dialog=>dialog.accept())
  await page.getByRole('button',{name:'Confirmar baja'}).click()
  await expect(page.getByText('Confirmado',{exact:true})).toBeVisible()
  await expect(page.getByText('Costo total base',{exact:true})).toBeVisible()
  await expect(page.getByRole('link',{name:'Ver asiento de baja'})).toBeVisible()
  const lossId=page.url().split('/').at(-1)
  const loss=await get('inventory_write_offs/'+lossId+'/')
  expect(Number(loss.total_base)).toBe(returns?20:-Number(source.adjustments))
  await scan()
  await page.screenshot({path:`../var/${evidence}-writeoff.png`})
  let creditNote, debitNote
  if (returns) {
    const createReturn = async(resource:string, original:{id:string}, ref:string) => {
      await page.goto(ui+resource+'/new?invoice='+original.id)
      await page.getByLabel('Referencia',{exact:true}).fill(ref+suffix)
      await page.getByLabel('Fecha',{exact:true}).fill('2026-12-19')
      await page.getByRole('button',{name:'Cargar líneas de factura',exact:true}).click()
      await page.getByLabel('Cantidad 1',{exact:true}).fill('2')
      await page.getByRole('combobox',{name:'Almacén de devolución física',exact:true}).selectOption(warehouse.id)
      await scan()
      await page.getByRole('button',{name:'Guardar borrador'}).click()
      await expect(page.getByRole('heading',{name:ref+suffix,exact:true})).toBeVisible()
      page.once('dialog',dialog=>dialog.accept())
      await page.getByRole('button',{name:'Contabilizar',exact:true}).click()
      await expect(page.getByText('Variación del valor de inventario (base)',{exact:true})).toBeVisible()
      await expect(page.getByRole('link',{name:'Ver movimientos del almacén'})).toBeVisible()
      await scan()
      await page.screenshot({path:`../var/${evidence}-${resource}.png`})
      return get(resource+'/'+page.url().split('/').at(-1)+'/')
    }
    creditNote=await createReturn('credit_notes',sale,'NC-')
    debitNote=await createReturn('debit_notes',secondPurchase,'ND-')
    expect(Number(creditNote.inventory_value_delta_base)).toBe(20)
    expect(Number(debitNote.inventory_value_delta_base)).toBe(-40)
  }
  await page.goto(ui+'inventory_items?tab=valuation')
  await page.getByLabel('Código de artículo exacto').fill(itemCode)
  await page.getByRole('button',{name:'Buscar',exact:true}).last().click()
  const row=page.getByRole('row').filter({hasText:itemCode})
  await expect(row.getByRole('cell',{name:source.physical_quantity,exact:true})).toHaveCount(2)
  await expect(row.getByRole('cell',{name:Number(source.closing_value)+' COP',exact:true})).toBeVisible()
  await expect(row.getByText('Conciliado',{exact:true})).toBeVisible()
  await scan()
  await page.screenshot({path:`../var/${evidence}-report.png`})
  const result=await get('inventory_items/valuation/?item_code='+itemCode+'&as_of=2026-12-19')
  const valuation=result.results[0]
  expect(Number(valuation.value_base)).toBe(Number(source.closing_value))
  expect(Number(valuation.physical_quantity)).toBe(Number(source.physical_quantity))
  expect(Number(valuation.owned_quantity)).toBe(5)
  const costHistory = await get('inventory_items/'+product.id+'/cost_movements/')
  const purchaseValue = costHistory.results.filter((layer:{resource:string;is_reversal:boolean})=>layer.resource==='purchase_invoices'&&!layer.is_reversal)
    .reduce((total:number, layer:{value_base:string})=>total+Number(layer.value_base),0)
  expect(purchaseValue).toBe(Number(source.purchases))
  const parity={manager:source,exotic_manager:{purchases:String(purchaseValue),cost_of_sales:String(-Number(sale.inventory_cost_base)),
    adjustments:String(-Number(loss.total_base)+Number(creditNote?.inventory_value_delta_base??0)+Number(debitNote?.inventory_value_delta_base??0)),closing_value:String(Number(valuation.value_base)),physical_quantity:String(Number(valuation.physical_quantity)),owned_quantity:String(Number(valuation.owned_quantity))}}
  await writeFile(`../var/${evidence}-source-comparison.json`,JSON.stringify(parity,null,2))
  await row.getByRole('link',{name:'Mercancía '+suffix}).click()
  await expect(page.getByRole('link',{name:'BI-'+suffix})).toBeVisible()
  await expect(page.getByRole('link',{name:'S1-'+suffix})).toBeVisible()
  if (fifo) {
    const lots = page.getByRole('list', {name:'Lotes consumidos FIFO'})
    await expect(lots).toHaveCount(returns?3:2)
    if (returns) await expect(lots.first().getByRole('link',{name:'P2-'+suffix})).toBeVisible()
    else {
      await expect(lots.first().getByRole('link',{name:'P1-'+suffix})).toBeVisible()
      expect(Number(valuation.value_base)).toBe(Number(source.fifo_worksheet_value))
    }
  }
  await page.screenshot({path:`../var/${evidence}-history.png`})
  if (manual) {
    await expect(page.getByText('Costo unitario manual 12',{exact:true})).toHaveCount(2)
    await page.getByRole('button',{name:'Ajustar valor contable'}).click()
    await page.getByLabel('Fecha efectiva').fill('2026-12-19')
    await page.getByLabel('Nuevo valor contable base').fill('60')
    await page.getByLabel('Cuenta de ajuste').selectOption(cost.id)
    await page.getByLabel('Motivo',{exact:true}).fill('Ajuste del valor restante')
    await page.evaluate(()=>window.scrollTo(0,0))
    await scan()
    await page.getByRole('button',{name:'Contabilizar ajuste'}).click()
    const adjustments=page.getByRole('region',{name:'Ajustes de valoración'})
    await expect(adjustments.getByRole('cell',{name:'60',exact:true})).toBeVisible()
    await expect(adjustments.getByRole('link',{name:'Ver ajuste'})).toBeVisible()
    await page.screenshot({path:`../var/${evidence}-adjustment.png`})
    await adjustments.getByRole('button',{name:'Revertir'}).click()
    await page.getByLabel('Fecha efectiva').fill('2026-12-20')
    await page.getByLabel('Motivo',{exact:true}).fill('Reversión de prueba')
    await page.getByRole('button',{name:'Confirmar reversión'}).click()
    await expect(adjustments.getByText('Revertido',{exact:true})).toBeVisible()
  }
  if (returns) {
    await action('debit_notes',debitNote,'reverse',{effective_date:'2026-12-20',reason:'Reversión de devolución'})
    await action('credit_notes',creditNote,'reverse',{effective_date:'2026-12-20',reason:'Reversión de devolución'})
  }
  await page.getByRole('link',{name:'BI-'+suffix}).click()
  await page.getByRole('button',{name:'Revertir movimiento'}).click()
  await page.getByLabel('Fecha de reversión').fill('2026-12-20')
  page.once('dialog',dialog=>dialog.accept())
  await page.getByRole('button',{name:'Confirmar reversión'}).click()
  await expect(page.getByText('Revertido',{exact:true})).toBeVisible()
  const restored=(await get('inventory_items/valuation/?item_code='+itemCode+'&as_of=2026-12-20')).results[0]
  expect(Number(restored.value_base)).toBe(Number(source.closing_value)-Number(source.adjustments))
  expect(Number(restored.physical_quantity)).toBe(7)
  expect(Number(restored.owned_quantity)).toBe(7)
  if (combined) {
    await action('sales_invoices',await get('sales_invoices/'+sale.id+'/'),'reverse',{effective_date:'2026-12-20',reason:'Reversión de factura con entrega'})
    const delivery=await get('delivery_notes/'+sale.physical_document_id+'/')
    expect(delivery.status).toBe('reversed')
    const restoredSale=(await get('inventory_items/valuation/?item_code='+itemCode+'&as_of=2026-12-20')).results[0]
    expect(Number(restoredSale.owned_quantity)).toBe(10)
    expect(Number(restoredSale.physical_quantity)).toBe(10)
    expect(Number(restoredSale.value_base)).toBe(140)
  }
  await page.setViewportSize({width:320,height:800})
  await page.goto(ui+'inventory_items?tab=valuation')
  await expect(page.getByRole('heading',{name:'Productos de inventario',exact:true})).toBeVisible()
  expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(321)
  await scan()
})
