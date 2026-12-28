import AxeBuilder from '@axe-core/playwright'
import { expect, test } from '@playwright/test'
import { readFile, writeFile } from 'node:fs/promises'
import type { components } from '../src/shared/generated'

type Transfer = components['schemas']['Transfer']
type Reconciliation = components['schemas']['Reconciliation']

test('transferencias y conciliación de extractos comparadas con ManagerServer', async ({ page }) => {
  test.setTimeout(120_000)
  test.skip(
    !process.env.E2E_TREASURY_USER || !process.env.E2E_TREASURY_PASSWORD,
    'Requiere cuenta y empresa sintéticas de tesorería.',
  )
  const source = JSON.parse(await readFile('../tests/fixtures/legacy_treasury/dataset.json', 'utf8'))
  const comparable = source.official_bank_reconciliations as Array<Record<string, string>>
  await page.goto('/')
  await page.getByLabel('Usuario', { exact: true }).fill(process.env.E2E_TREASURY_USER!)
  await page.getByLabel('Contraseña', { exact: true }).fill(process.env.E2E_TREASURY_PASSWORD!)
  await page.getByRole('button', { name: 'Ingresar', exact: true }).click()
  const guide = page.locator('dialog.guide-dialog[open]')
  const company = page.getByRole('link', { name: /ExoticManager · Tesorería fase 7/ })
  await expect(guide.or(company)).toBeVisible()
  if (await guide.isVisible()) await guide.getByRole('button', { name: 'Omitir guía' }).click()
  await company.click()
  const business = page.url().match(/businesses\/([^/]+)/)?.[1]
  const csrf = (await page.context().cookies()).find((cookie) => cookie.name === 'csrftoken')?.value
  if (!business || !csrf) throw new Error('Empresa de tesorería no disponible')
  const prefix = '/api/v1/businesses/' + business + '/',
    ui = '/businesses/' + business + '/'
  const headers = { 'X-CSRFToken': csrf, Origin: new URL(page.url()).origin }
  const create = async (resource: string, data: Record<string, unknown>) => {
    const response = await page.request.post(prefix + resource + '/', { data, headers })
    expect(response.status(), await response.text()).toBe(201)
    return response.json()
  }
  const get = async (resource: string) => {
    const response = await page.request.get(prefix + resource)
    expect(response.status(), await response.text()).toBe(200)
    return response.json()
  }
  const scan = async () => {
    const result = await new AxeBuilder({ page })
      .withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'])
      .analyze()
    expect(result.violations).toEqual([])
  }
  const suffix = crypto.randomUUID().slice(0, 8)
  const asset = await create('ledger/account_groups', {
    code: 'A' + suffix,
    name: 'Activo tesorería',
    kind: 'asset',
  })
  const equity = await create('ledger/account_groups', {
    code: 'E' + suffix,
    name: 'Patrimonio tesorería',
    kind: 'equity',
  })
  const fromAccount = await create('ledger/accounts', {
    code: 'BA' + suffix,
    name: 'Banco A',
    role: 'bank_cash',
    group_id: asset.id,
  })
  const toAccount = await create('ledger/accounts', {
    code: 'BB' + suffix,
    name: 'Banco B',
    role: 'bank_cash',
    group_id: asset.id,
  })
  const capital = await create('ledger/accounts', {
    code: 'CA' + suffix,
    name: 'Capital',
    group_id: equity.id,
  })
  const currency = (await get('currencies/')).results.find((row: { is_base: boolean }) => row.is_base)
  const periods = (await get('ledger/periods/?page_size=100')).results
  if (
    !periods.some(
      (row: { start_date: string; end_date: string }) =>
        row.start_date <= '2026-12-19' && row.end_date >= '2026-12-21',
    )
  )
    await create('ledger/periods', {
      name: 'Diciembre tesorería',
      start_date: '2026-12-01',
      end_date: '2026-12-31',
    })
  const from = await create('bank_and_cash_accounts', {
    code: 'A' + suffix,
    name: 'Banco A ' + suffix,
    account_id: fromAccount.id,
    currency_id: currency.id,
  })
  const to = await create('bank_and_cash_accounts', {
    code: 'B' + suffix,
    name: 'Banco B ' + suffix,
    account_id: toAccount.id,
    currency_id: currency.id,
  })
  const funding = await create('journal_entries', {
    entry_date: '2026-12-19',
    description: 'Aporte de capital',
    lines: [
      {
        account_id: fromAccount.id,
        currency_id: currency.id,
        debit: '100',
        credit: '0',
        description: 'Aporte inicial',
      },
      { account_id: capital.id, currency_id: currency.id, debit: '0', credit: '100', description: 'Capital' },
    ],
  })
  const post = await page.request.post(prefix + 'journal_entries/' + funding.id + '/post/', {
    data: {},
    headers: { ...headers, 'If-Match': `"${funding.version}"` },
  })
  expect(post.status(), await post.text()).toBe(200)
  await page.goto(ui + 'inter_account_transfers/new')
  await page.getByLabel(/Referencia/).fill('TR-' + suffix)
  await page.getByLabel('Fecha de transferencia').fill('2026-12-20')
  await page.getByLabel('Cuenta de origen', { exact: true }).selectOption(from.id)
  await page.getByLabel('Cuenta de destino', { exact: true }).selectOption(to.id)
  await page.getByLabel(/Importe enviado/).fill('30')
  await expect(page.getByLabel(/Importe recibido/)).toHaveValue('30')
  await scan()
  await page.getByRole('button', { name: 'Guardar borrador' }).click()
  await expect(page.getByRole('heading', { name: 'TR-' + suffix })).toBeVisible()
  page.once('dialog', (dialog) => dialog.accept())
  await page.getByRole('button', { name: 'Contabilizar', exact: true }).click()
  await expect(page.getByText(/Contabilizada/)).toBeVisible()
  const transferId = page.url().split('/').at(-1)
  const transfer: Transfer = await get('inter_account_transfers/' + transferId + '/')
  expect(Number(transfer.sent_amount)).toBe(Number(source.official_transfers[0].sent_amount))
  expect(Number(transfer.received_amount)).toBe(Number(source.official_transfers[0].received_amount))
  await expect(page.getByRole('link', { name: 'Ver asiento contable' })).toBeVisible()
  await scan()
  await page.screenshot({ path: '../var/phase7-treasury-transfer.png' })

  const reconcile = async (bankId: string, day: string, balance: string, ref: string) => {
    await page.goto(ui + 'bank_reconciliations/new')
    await page.getByLabel('Referencia', { exact: true }).fill(ref)
    await page.getByLabel('Fecha de corte del extracto').fill(day)
    await page.getByLabel('Cuenta bancaria', { exact: true }).selectOption(bankId)
    await page.getByLabel(/Saldo final según extracto/).fill(balance)
    await page.getByRole('button', { name: 'Guardar borrador' }).click()
    await expect(page.getByRole('heading', { name: ref })).toBeVisible()
  }
  const confirm = async (): Promise<Reconciliation> => {
    page.once('dialog', (dialog) => dialog.accept())
    await page.getByRole('button', { name: 'Confirmar conciliación' }).click()
    await expect(page.getByText(/· Conciliada/)).toBeVisible()
    return get('bank_reconciliations/' + page.url().split('/').at(-1) + '/')
  }
  await reconcile(from.id, '2026-12-20', '100', 'CB-A-' + suffix)
  await expect(page.getByRole('button', { name: 'Confirmar conciliación' })).toBeDisabled()
  await page.getByRole('checkbox', { name: /Aporte inicial/ }).click()
  await expect(page.getByRole('checkbox', { name: /Aporte inicial/ })).toBeChecked()
  await expect(page.getByRole('button', { name: 'Confirmar conciliación' })).toBeEnabled()
  await scan()
  const first = await confirm()
  expect(Number(first.totals.pending_withdrawals)).toBe(30)
  await page.screenshot({ path: '../var/phase7-treasury-reconciliation.png' })
  await reconcile(to.id, '2026-12-20', '30', 'CB-B-' + suffix)
  await page.getByRole('button', { name: 'Marcar página', exact: true }).click()
  await expect(page.getByRole('button', { name: 'Confirmar conciliación' })).toBeEnabled()
  const second = await confirm()
  await reconcile(from.id, '2026-12-21', '70', 'CB-C-' + suffix)
  await expect(page.getByRole('checkbox', { name: /Aporte inicial/ })).toBeChecked()
  await expect(page.getByRole('checkbox', { name: /Aporte inicial/ })).toBeDisabled()
  await page.getByRole('button', { name: 'Marcar página', exact: true }).click()
  await expect(page.getByRole('button', { name: 'Confirmar conciliación' })).toBeEnabled()
  const latest = await confirm()
  const actual = [first, second, latest].map((record) => ({
    statement_balance: record.statement_balance,
    ...record.totals,
  }))
  for (const result of actual) {
    const original = comparable.find(
      (row) => Number(row.statement_balance) === Number(result.statement_balance),
    )!
    for (const key of [
      'statement_balance',
      'book_balance',
      'cleared_balance',
      'pending_deposits',
      'pending_withdrawals',
      'difference',
    ] as const)
      expect(Number(result[key])).toBe(Number(original[key]))
  }
  await writeFile(
    '../var/phase7-treasury-source-comparison.json',
    JSON.stringify({ manager: comparable, exotic_manager: actual }, null, 2),
  )
  await page.setViewportSize({ width: 320, height: 800 })
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(321)
  await scan()
  await page.screenshot({ path: '../var/phase7-treasury-mobile.png', fullPage: true })
  await page.getByRole('button', { name: 'Revertir', exact: true }).click()
  await page.getByLabel('Motivo', { exact: true }).fill('Corrección de extracto')
  await page.getByRole('button', { name: 'Confirmar reversión' }).click()
  await expect(page.getByText(/· Revertida/)).toBeVisible()
})
