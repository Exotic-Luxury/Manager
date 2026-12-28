import AxeBuilder from '@axe-core/playwright'
import { expect, test } from '@playwright/test'

test('fase 7: recepción parcial, existencias, traslado, entrega y reversión', async ({ page }) => {
  test.setTimeout(120_000)
  const password = process.env.EXOTIC_DEMO_PASSWORD
  if (!password) throw new Error('Configure EXOTIC_DEMO_PASSWORD.')
  await page.goto('/')
  await page.getByLabel('Usuario', { exact: true }).fill(process.env.E2E_USERNAME ?? 'exotic_demo')
  await page.getByLabel('Contraseña', { exact: true }).fill(password)
  await page.getByRole('button', { name: 'Ingresar', exact: true }).click()
  await page.getByRole('link', { name: /ExoticManager · Inventario fase 7/ }).click()
  const business = page.url().match(/businesses\/([^/]+)/)?.[1]
  const csrf = (await page.context().cookies()).find(cookie => cookie.name === 'csrftoken')?.value
  if (!business || !csrf) throw new Error('Empresa de inventario no disponible')
  const prefix = '/api/v1/businesses/' + business + '/', ui = '/businesses/' + business + '/'
  const headers = { 'X-CSRFToken': csrf, Origin: new URL(page.url()).origin }
  const create = async (resource: string, data: Record<string, unknown>) => {
    const r = await page.request.post(prefix + resource + '/', { data, headers })
    expect(r.status(), await r.text()).toBe(201)
    return r.json()
  }
  const action = async (resource: string, doc: { id: string; version: number }, name: string) => {
    const r = await page.request.post(prefix + resource + '/' + doc.id + '/' + name + '/', {
      headers: { ...headers, 'If-Match': '"' + doc.version + '"' }, data: {},
    })
    expect(r.status(), await r.text()).toBe(200)
    return r.json()
  }
  const assertAccessible = async () => {
    const scan = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa']).analyze()
    expect(scan.violations).toEqual([])
  }
  const clickConfirm = async (name: string) => {
    page.once('dialog', dialog => dialog.accept())
    await page.getByRole('button', { name, exact: true }).click()
  }
  const suffix = crypto.randomUUID().slice(0, 8)
  const day = new Date().toLocaleDateString('sv-SE', { timeZone: 'America/Bogota' })
  const periods = (await (await page.request.get(prefix + 'ledger/periods/?page_size=100')).json()).results
  if (!periods.some((period: { start_date: string; end_date: string }) => period.start_date <= day && period.end_date >= day))
    await create('ledger/periods', { name: 'Inventario ' + day, start_date: day, end_date: day })
  const asset = await create('ledger/account_groups', { code: 'A' + suffix, name: 'Activo ' + suffix, kind: 'asset' })
  const liability = await create('ledger/account_groups', { code: 'L' + suffix, name: 'Pasivo ' + suffix, kind: 'liability' })
  const income = await create('ledger/account_groups', { code: 'I' + suffix, name: 'Ingreso ' + suffix, kind: 'income' })
  const receivable = await create('ledger/accounts', { code: 'AR' + suffix, name: 'Clientes', role: 'receivable', group_id: asset.id })
  const payable = await create('ledger/accounts', { code: 'AP' + suffix, name: 'Proveedores', role: 'payable', group_id: liability.id })
  const inventory = await create('ledger/accounts', { code: 'ST' + suffix, name: 'Inventario', role: 'inventory', group_id: asset.id })
  const revenue = await create('ledger/accounts', { code: 'VE' + suffix, name: 'Ventas', group_id: income.id })
  const customer = await create('customers', { code: 'C' + suffix, name: 'Cliente ' + suffix, control_account_id: receivable.id })
  const supplier = await create('suppliers', { code: 'P' + suffix, name: 'Proveedor ' + suffix, control_account_id: payable.id })
  const product = await create('inventory_items', { item_code: 'SKU-' + suffix, name: 'Producto ' + suffix,
    inventory_account_id: inventory.id, sales_account_id: revenue.id, unit_name: 'Unidad' })
  const source = await create('inventory_locations', { code: 'A-' + suffix, name: 'Principal ' + suffix })
  const target = await create('inventory_locations', { code: 'B-' + suffix, name: 'Secundario ' + suffix })
  const currency = (await (await page.request.get(prefix + 'currencies/')).json()).results.find((r: { is_base: boolean }) => r.is_base)
  const makeOrder = async (resource: string, party: string, qty: string) => action(resource, await create(resource, {
    reference: resource + '-' + suffix, party_id: party, currency_id: currency.id, document_date: day,
    lines: [{ inventory_item_id: product.id, quantity: qty, unit_price: '100' }],
  }), 'issue')
  const order = await makeOrder('purchase_orders', supplier.id, '10')
  await page.goto(ui + 'purchase_orders/' + order.id)
  await page.getByRole('link', { name: 'Registrar recepción', exact: true }).click()
  await expect(page.getByLabel('Cantidad 1', { exact: true })).toHaveValue('10')
  await page.getByLabel('Referencia', { exact: true }).fill('GR-' + suffix)
  await page.getByRole('combobox', { name: 'Almacén', exact: true }).selectOption(source.id)
  await page.getByLabel('Cantidad 1', { exact: true }).fill('8')
  await assertAccessible()
  await page.getByRole('button', { name: 'Guardar borrador' }).click()
  await expect(page.getByRole('heading', { name: 'GR-' + suffix, exact: true })).toBeVisible()
  await clickConfirm('Recibir mercancía')
  await expect(page.getByText('Confirmado', { exact: true })).toBeVisible()
  await page.getByRole('link', { name: 'Abrir orden' }).click()
  await expect(page.getByRole('cell', { name: '2', exact: true })).toBeVisible()
  await page.getByRole('link', { name: 'Ver recepciones' }).click()
  await page.getByRole('link', { name: 'GR-' + suffix }).click()
  await page.getByRole('link', { name: 'Consultar existencias del almacén' }).click()
  await expect(page.getByRole('cell', { name: '8', exact: true })).toBeVisible()
  await assertAccessible()
  await page.getByRole('link', { name: 'Historial de existencias' }).click()
  await expect(page.getByRole('link', { name: 'GR-' + suffix })).toBeVisible()
  await assertAccessible()
  await page.goto(ui + 'inventory_transfers/new')
  await page.getByLabel('Referencia', { exact: true }).fill('TR-' + suffix)
  await page.getByRole('combobox', { name: 'Almacén de origen' }).selectOption(source.id)
  await page.getByRole('combobox', { name: 'Almacén de destino' }).selectOption(target.id)
  await page.getByRole('combobox', { name: 'Producto 1' }).selectOption(product.id)
  await page.getByLabel('Cantidad 1', { exact: true }).fill('3')
  await page.getByRole('button', { name: 'Guardar borrador' }).click()
  await expect(page.getByRole('heading', { name: 'TR-' + suffix })).toBeVisible()
  await clickConfirm('Trasladar mercancía')
  await expect(page.getByText('Confirmado', { exact: true })).toBeVisible()
  const sale = await makeOrder('sales_orders', customer.id, '2')
  await page.goto(ui + 'sales_orders/' + sale.id)
  await page.getByRole('link', { name: 'Registrar entrega' }).click()
  await page.getByLabel('Referencia', { exact: true }).fill('DN-' + suffix)
  await page.getByRole('combobox', { name: 'Almacén', exact: true }).selectOption(target.id)
  await page.getByRole('button', { name: 'Guardar borrador' }).click()
  await expect(page.getByRole('heading', { name: 'DN-' + suffix })).toBeVisible()
  await clickConfirm('Entregar mercancía')
  await expect(page.getByText('Confirmado', { exact: true })).toBeVisible()
  await page.getByRole('link', { name: 'Consultar existencias del almacén' }).click()
  await expect(page.getByRole('cell', { name: '1', exact: true })).toBeVisible()
  await page.getByRole('link', { name: 'Historial de existencias' }).click()
  await page.getByRole('link', { name: 'DN-' + suffix }).click()
  await page.getByRole('button', { name: 'Revertir movimiento' }).click()
  await expect(page.getByRole('dialog',{name:'Revertir movimiento'})).toBeVisible()
  await clickConfirm('Confirmar reversión')
  await expect(page.getByText('Revertido', { exact: true })).toBeVisible()
  await page.getByRole('link', { name: 'Consultar existencias del almacén' }).click()
  await expect(page.getByRole('cell', { name: '3', exact: true })).toBeVisible()
  await page.screenshot({ path: '../var/phase7-stock-balances.png', fullPage: true })
  await page.getByRole('link', { name: 'Historial de existencias' }).click()
  await expect(page.getByText('Reversión', { exact: true })).toBeVisible()
  await page.screenshot({ path: '../var/phase7-stock-history.png', fullPage: true })
  await page.setViewportSize({ width: 320, height: 800 })
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(321)
  await assertAccessible()
})
