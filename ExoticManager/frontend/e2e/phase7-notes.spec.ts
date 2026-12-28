import AxeBuilder from '@axe-core/playwright'
import { expect, test } from '@playwright/test'
import { readFile, writeFile } from 'node:fs/promises'

test('notas de crédito y débito, cartera y devolución bancaria conciliadas con ManagerServer', async ({
  page,
}) => {
  test.setTimeout(120_000)
  test.skip(
    !process.env.E2E_NOTES_USER || !process.env.E2E_NOTES_PASSWORD,
    'Requiere empresa sintética de notas.',
  )
  const dataset = JSON.parse(await readFile('../tests/fixtures/legacy_notes/dataset.json', 'utf8'))
  const reference = (name: string) => {
    const row = dataset.records.find(
      (record: { data?: { reference?: string } }) => record.data?.reference === name,
    )
    return dataset.official_documents.find((view: { document_id: string }) => view.document_id === row.id)
  }
  await page.goto('/')
  await page.getByLabel('Usuario', { exact: true }).fill(process.env.E2E_NOTES_USER!)
  await page.getByLabel('Contraseña', { exact: true }).fill(process.env.E2E_NOTES_PASSWORD!)
  await page.getByRole('button', { name: 'Ingresar', exact: true }).click()
  const guide = page.locator('dialog.guide-dialog[open]'),
    company = page.getByRole('link', { name: /ExoticManager · Notas fase 7/ })
  await expect(guide.or(company).first()).toBeVisible()
  if (await guide.isVisible()) await guide.getByRole('button', { name: 'Omitir guía' }).click()
  await company.click()
  const business = page.url().match(/businesses\/([^/]+)/)?.[1]
  const csrf = (await page.context().cookies()).find((cookie) => cookie.name === 'csrftoken')?.value
  if (!business || !csrf) throw new Error('Empresa de notas no disponible')
  const prefix = '/api/v1/businesses/' + business + '/',
    ui = '/businesses/' + business + '/'
  const headers = { 'X-CSRFToken': csrf, Origin: new URL(page.url()).origin }
  const create = async (resource: string, data: Record<string, unknown>) => {
    const result = await page.request.post(prefix + resource + '/', { data, headers })
    expect(result.status(), await result.text()).toBe(201)
    return result.json()
  }
  const get = async (resource: string) => {
    const result = await page.request.get(prefix + resource)
    expect(result.status(), await result.text()).toBe(200)
    return result.json()
  }
  const post = async (resource: string, doc: { id: string; version: number }) => {
    const result = await page.request.post(prefix + resource + '/' + doc.id + '/post/', {
      data: {},
      headers: { ...headers, 'If-Match': `"${doc.version}"` },
    })
    expect(result.status(), await result.text()).toBe(200)
    return result.json()
  }
  const scan = async () => {
    await page.evaluate(() => window.scrollTo(0, 0))
    const result = await new AxeBuilder({ page })
      .withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'])
      .analyze()
    expect(result.violations).toEqual([])
  }
  const suffix = crypto.randomUUID().slice(0, 8)
  const asset = await create('ledger/account_groups', { code: 'A' + suffix, name: 'Activo', kind: 'asset' })
  const liability = await create('ledger/account_groups', {
    code: 'L' + suffix,
    name: 'Pasivo',
    kind: 'liability',
  })
  const income = await create('ledger/account_groups', { code: 'I' + suffix, name: 'Ventas', kind: 'income' })
  const expense = await create('ledger/account_groups', {
    code: 'E' + suffix,
    name: 'Compras',
    kind: 'expense',
  })
  const ar = await create('ledger/accounts', {
    code: 'AR' + suffix,
    name: 'Clientes',
    role: 'receivable',
    group_id: asset.id,
  })
  const ap = await create('ledger/accounts', {
    code: 'AP' + suffix,
    name: 'Proveedores',
    role: 'payable',
    group_id: liability.id,
  })
  const bankAccount = await create('ledger/accounts', {
    code: 'BA' + suffix,
    name: 'Banco',
    role: 'bank_cash',
    group_id: asset.id,
  })
  const taxAccount = await create('ledger/accounts', {
    code: 'TX' + suffix,
    name: 'IVA',
    role: 'tax',
    group_id: liability.id,
  })
  const revenue = await create('ledger/accounts', {
    code: 'IN' + suffix,
    name: 'Ventas',
    group_id: income.id,
  })
  const cost = await create('ledger/accounts', { code: 'EX' + suffix, name: 'Gastos', group_id: expense.id })
  const base = (await get('currencies/')).results.find((row: { is_base: boolean }) => row.is_base)
  const periods = (await get('ledger/periods/?page_size=100')).results
  if (
    !periods.some(
      (row: { start_date: string; end_date: string }) =>
        row.start_date <= '2026-12-19' && row.end_date >= '2026-12-21',
    )
  )
    await create('ledger/periods', {
      name: 'Diciembre de notas',
      start_date: '2026-12-01',
      end_date: '2026-12-31',
    })
  const customer = await create('customers', {
    name: 'Cliente ' + suffix,
    code: 'C' + suffix,
    control_account_id: ar.id,
  })
  const supplier = await create('suppliers', {
    name: 'Proveedor ' + suffix,
    code: 'S' + suffix,
    control_account_id: ap.id,
  })
  const tax = await create('taxes/codes', { code: 'IVA' + suffix, name: 'IVA 19%' })
  await create('taxes/rates', {
    tax_code_id: tax.id,
    effective_date: '2026-12-01',
    mode: 'standard',
    reverse_charge: false,
    components: [{ name: 'IVA', percentage: '19', account_id: taxAccount.id }],
  })
  const bank = await create('bank_and_cash_accounts', {
    name: 'Banco notas ' + suffix,
    code: 'B' + suffix,
    account_id: bankAccount.id,
    currency_id: base.id,
  })
  const document = async (resource: string, party: string, account: string, ref: string) =>
    post(
      resource,
      await create(resource, {
        reference: ref,
        description: 'Servicio',
        party_id: party,
        document_date: '2026-12-19',
        currency_id: base.id,
        lines: [
          {
            account_id: account,
            description: 'Servicio',
            quantity: '1',
            unit_price: '100',
            tax_code_id: tax.id,
          },
        ],
      }),
    )
  const sale = await document('sales_invoices', customer.id, revenue.id, 'FV-' + suffix)
  const purchase = await document('purchase_invoices', supplier.id, cost.id, 'FC-' + suffix)
  const issueNote = async (
    invoiceResource: string,
    invoiceId: string,
    link: string,
    noteResource: string,
    ref: string,
    price: string,
  ) => {
    await page.goto(ui + invoiceResource + '/' + invoiceId)
    await page.getByRole('link', { name: link, exact: true }).click()
    await page.getByLabel('Referencia', { exact: true }).fill(ref)
    await page.getByLabel('Fecha', { exact: true }).fill('2026-12-20')
    await page.getByRole('button', { name: 'Cargar líneas de servicios', exact: true }).click()
    await page.getByLabel('Precio unitario 1', { exact: true }).fill(price)
    await scan()
    await page.getByRole('button', { name: 'Guardar borrador', exact: true }).click()
    await expect(page.getByRole('button', { name: 'Contabilizar', exact: true })).toBeVisible()
    page.once('dialog', (dialog) => dialog.accept())
    await page.getByRole('button', { name: 'Contabilizar', exact: true }).click()
    await expect(page.getByText('Contabilizado', { exact: true }).first()).toBeVisible()
    return get(noteResource + '/' + page.url().split('/').at(-1) + '/')
  }
  const credit = await issueNote(
    'sales_invoices',
    sale.id,
    'Emitir nota de crédito',
    'credit_notes',
    'NC-' + suffix,
    '20',
  )
  await scan()
  await page.screenshot({ path: '../var/phase7-notes-credit.png' })
  const debit = await issueNote(
    'purchase_invoices',
    purchase.id,
    'Emitir nota de débito',
    'debit_notes',
    'ND-' + suffix,
    '10',
  )
  const saleResult = await get('sales_invoices/' + sale.id + '/'),
    purchaseResult = await get('purchase_invoices/' + purchase.id + '/')
  expect(Number(credit.total)).toBe(Number(reference('NC-01').total))
  expect(Number(debit.total)).toBe(Number(reference('ND-01').total))
  expect(Number(saleResult.outstanding)).toBe(Number(reference('FV-01').outstanding))
  expect(Number(purchaseResult.outstanding)).toBe(Number(reference('FC-01').outstanding))
  await writeFile(
    '../var/phase7-notes-source-comparison.json',
    JSON.stringify(
      {
        manager: {
          credit: reference('NC-01').total,
          debit: reference('ND-01').total,
          receivable: reference('FV-01').outstanding,
          payable: reference('FC-01').outstanding,
        },
        exotic_manager: {
          credit: credit.total,
          debit: debit.total,
          receivable: saleResult.outstanding,
          payable: purchaseResult.outstanding,
        },
      },
      null,
      2,
    ),
  )
  const standalone = await post(
    'credit_notes',
    await create('credit_notes', {
      reference: 'SALDO-' + suffix,
      document_date: '2026-12-20',
      currency_id: base.id,
      party_id: customer.id,
      lines: [{ description: 'Crédito a favor', quantity: '1', unit_price: '15', account_id: revenue.id }],
    }),
  )
  await page.goto(ui + 'credit_notes/' + standalone.id)
  await page.getByRole('button', { name: 'Aplicar a factura', exact: true }).click()
  await page.getByLabel('Factura pendiente', { exact: true }).selectOption(sale.id)
  await page.getByLabel(/Saldo a aplicar/).fill('10')
  await page.getByRole('button', { name: 'Confirmar aplicación', exact: true }).click()
  await expect(page.getByText('Disponible 5 COP', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Devolución bancaria', exact: true }).click()
  await page.getByLabel('Banco o caja', { exact: true }).selectOption(bank.id)
  await page.getByLabel(/Saldo a aplicar/).fill('5')
  await page.getByRole('button', { name: 'Registrar devolución', exact: true }).click()
  await expect(page.getByText('Disponible 0 COP', { exact: true })).toBeVisible()
  await scan()
  await page.screenshot({ path: '../var/phase7-notes-applications.png' })
  const applications = (await get('credit_notes/' + standalone.id + '/applications/')).results
  const refund = applications.find(
    (row: { bank_account_id: string | null }) => row.bank_account_id === bank.id,
  )
  expect(refund.posting_id).toBeTruthy()
  const posting = await get('ledger/postings/' + refund.posting_id + '/')
  expect(posting.resource_document_id).toBe(standalone.id)
  await page.setViewportSize({ width: 320, height: 800 })
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(321)
  await scan()
  await page.screenshot({ path: '../var/phase7-notes-mobile.png', fullPage: true })
  const row = page.getByRole('row').filter({ hasText: 'Banco notas ' + suffix })
  await row.getByRole('button', { name: 'Revertir', exact: true }).click()
  await page.getByLabel('Motivo', { exact: true }).fill('Corrección')
  await page.getByRole('button', { name: 'Revertir aplicación', exact: true }).click()
  await expect(page.getByText('Disponible 5 COP', { exact: true })).toBeVisible()
})
