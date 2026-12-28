import AxeBuilder from '@axe-core/playwright'
import { expect, test, type Page } from '@playwright/test'

const tags = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa']

async function signIn(page: Page) {
  const password = process.env.EXOTIC_DEMO_PASSWORD
  if (!password) throw new Error('Configure EXOTIC_DEMO_PASSWORD.')
  await page.goto('/')
  await page.getByLabel('Usuario', { exact: true }).fill(process.env.E2E_USERNAME ?? 'exotic_demo')
  await page.getByLabel('Contraseña', { exact: true }).fill(password)
  await page.getByRole('button', { name: 'Ingresar', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Empresas', exact: true })).toBeVisible()
}

async function settle(page: Page) {
  await expect(page.locator('main')).toBeVisible()
  await expect.poll(async () => page.locator('.loading:visible').count(), { timeout: 15000 }).toBe(0)
  await expect(page.locator('main .notice.error')).toHaveCount(0)
}

test('accesibilidad WCAG A y AA de las pantallas y formularios del MVP', async ({ page }, testInfo) => {
  test.setTimeout(240000)
  const results: Array<{
    screen: string
    passed: number
    violations: Array<{ rule: string; impact: string | null; nodes: Array<{ target: string; summary: string }> }>
  }> = []

  async function scan(screen: string) {
    await settle(page)
    const report = await new AxeBuilder({ page }).withTags(tags).analyze()
    results.push({
      screen,
      passed: report.passes.length,
      violations: report.violations.map(({ id, impact, nodes }) => ({
        rule: id,
        impact: impact ?? null,
        nodes: nodes.map(node => ({ target: JSON.stringify(node.target), summary: node.failureSummary ?? '' })),
      })),
    })
  }

  try {
    await page.goto('/')
    await expect(page.getByRole('heading', { name: 'Iniciar sesión' })).toBeVisible()
    await scan('inicio de sesión')
    await page.setViewportSize({ width: 390, height: 844 })
    await scan('inicio de sesión móvil')
    await page.setViewportSize({ width: 1280, height: 800 })
    await signIn(page)
    await scan('empresas')
    await page.getByRole('link', { name: /ExoticManager · Piloto/ }).click()
    await expect(page.getByRole('navigation', { name: 'Menú principal' })).toBeVisible()
    await settle(page)
    const business = page.url().match(/\/businesses\/([^/]+)/)?.[1]
    if (!business) throw new Error('Empresa piloto no disponible.')
    const links = await page.getByRole('navigation', { name: 'Menú principal' }).getByRole('link').evaluateAll(
      elements => elements.map(element => ({ href: element.getAttribute('href')!, name: element.textContent!.trim() })),
    )
    expect(links.length).toBeGreaterThanOrEqual(23)
    for (const link of links) {
      await page.goto(link.href)
      await expect(page.getByRole('navigation', { name: 'Menú principal' })).toBeVisible()
      await scan(link.name)
    }
    const prefix = '/businesses/' + business + '/'
    const screens = [
      ['búsqueda exacta', 'search?q=INV-001'],
      ['nuevo cliente', 'customers/new'],
      ['nuevo proveedor', 'suppliers/new'],
      ['nuevo artículo', 'non_inventory_items/new'],
      ['nuevo asiento', 'journal_entries/new'],
      ['nueva orden de compra', 'purchase_orders/new'],
      ['nueva cotización de venta', 'sales_quotes/new'],
      ['nueva cotización de compra', 'purchase_quotes/new'],
      ['nueva orden de venta', 'sales_orders/new'],
      ['nueva factura de venta', 'sales_invoices/new'],
      ['nueva factura de compra', 'purchase_invoices/new'],
      ['nuevo pago', 'payments/new'],
      ['nuevo recibo', 'receipts/new'],
      ['nuevo código tributario', 'taxes/new?tab=codes'],
      ['nuevo campo personalizado', 'custom_fields/new'],
      ['balance de comprobación', 'reports?tab=trial_balance'],
      ['estado de resultados', 'reports?tab=profit_and_loss'],
      ['libro mayor', 'reports?tab=general_ledger'],
      ['cartera', 'reports?tab=portfolio'],
      ['saldos de bancos', 'reports?tab=bank_balances'],
      ['nueva suscripción', 'integrations/new?tab=subscriptions'],
      ['entregas', 'integrations?tab=deliveries'],
      ['eventos', 'integrations?tab=events'],
      ['credenciales', 'integrations?tab=credentials'],
    ]
    for (const [name, route] of screens) {
      await page.goto(prefix + route)
      await expect(page.getByRole('navigation', { name: 'Menú principal' })).toBeVisible()
      await scan(name)
    }
    await page.setViewportSize({ width: 390, height: 844 })
    await page.goto(prefix + 'customers')
    await scan('clientes móvil')
    await page.getByRole('button', { name: 'Abrir menú' }).click()
    await scan('menú móvil abierto')
    await page.goto(prefix + 'sales_invoices/new')
    await scan('nueva factura móvil')
  } finally {
    await testInfo.attach('wcag-a-aa.json', { body: JSON.stringify(results, null, 2), contentType: 'application/json' })
  }
  expect(results.flatMap(screen => screen.violations.map(violation => ({ screen: screen.screen, ...violation })))).toEqual([])
})

test('navegación por teclado, foco y reflujo móvil del espacio de trabajo', async ({ page }) => {
  test.setTimeout(60000)
  await signIn(page)
  await page.getByRole('link', { name: /ExoticManager · Piloto/ }).click()
  await expect(page.getByRole('heading', { name: 'Resumen', exact: true })).toBeVisible()
  const business = page.url().match(/\/businesses\/([^/]+)/)?.[1]
  if (!business) throw new Error('Empresa no disponible.')
  await page.goto('/businesses/' + business + '/customers')
  await settle(page)
  await page.keyboard.press('Tab')
  await expect(page.getByRole('link', { name: 'Saltar al contenido' })).toBeFocused()
  await page.keyboard.press('Enter')
  await expect(page.locator('#workspace-content')).toBeFocused()

  await page.setViewportSize({ width: 320, height: 800 })
  const toggle = page.getByRole('button', { name: 'Abrir menú' })
  await toggle.focus()
  await page.keyboard.press('Enter')
  const drawer = page.getByRole('dialog', { name: 'Menú de navegación' })
  await expect(drawer).toBeVisible()
  const close = drawer.getByRole('button', { name: 'Cerrar menú' })
  await expect(close).toBeFocused()
  await expect(page.locator('.workspace-main')).toHaveAttribute('inert', '')
  await page.keyboard.press('Shift+Tab')
  await expect(drawer.getByRole('button', { name: 'Cerrar sesión' })).toBeFocused()
  await page.keyboard.press('Tab')
  await expect(close).toBeFocused()
  await page.keyboard.press('Escape')
  await expect(drawer).toHaveCount(0)
  await expect(toggle).toBeFocused()
  await expect(toggle).toHaveAttribute('aria-expanded', 'false')
  await expect(page.locator('.workspace-main')).not.toHaveAttribute('inert', '')

  const routes = ['summary', 'customers', 'customers/new', 'purchase_orders/new', 'sales_invoices/new', 'sales_quotes/new', 'sales_orders/new', 'attachments',
    'journal_entries/new', 'reports?tab=portfolio', 'integrations?tab=subscriptions']
  for (const route of routes) {
    await page.goto('/businesses/' + business + '/' + route)
    await settle(page)
    const widths = await page.evaluate(() => ({ content: document.documentElement.scrollWidth, viewport: window.innerWidth }))
    expect(widths.content, route).toBeLessThanOrEqual(widths.viewport + 1)
  }
})
