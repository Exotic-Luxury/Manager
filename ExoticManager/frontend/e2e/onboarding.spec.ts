import AxeBuilder from '@axe-core/playwright'
import { expect, test, type Page } from '@playwright/test'

const tags = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa']
const companyName = process.env.E2E_GUIDE_BUSINESS ?? 'ExoticManager · Guía fase 9'

async function signIn(page: Page, username: string | undefined, password: string | undefined) {
  if (!username || !password) throw new Error('Configure las credenciales de un usuario nuevo de ensayo.')
  await page.goto('/')
  await page.getByLabel('Usuario', { exact: true }).fill(username)
  await page.getByLabel('Contraseña', { exact: true }).fill(password)
  await page.getByRole('button', { name: 'Ingresar', exact: true }).click()
}

async function state(page: Page) {
  const result = await page.request.get('/api/v1/auth/onboarding/')
  expect(result.status()).toBe(200)
  return result.json()
}

async function scan(page: Page) {
  const result = await new AxeBuilder({ page }).withTags(tags).analyze()
  expect(result.violations).toEqual([])
}

test('primer acceso, guía contextual, persistencia, pausa y finalización', async ({ page }) => {
  test.setTimeout(120000)
  const username = process.env.E2E_GUIDE_OWNER
  const password = process.env.E2E_GUIDE_OWNER_PASSWORD
  test.skip(!username || !password, 'Requiere un usuario nuevo con acceso de edición.')
  await signIn(page, username, password)
  const dialog = page.locator('dialog.guide-dialog[open]')
  const title = dialog.locator('#guide-title')
  await expect(title).toHaveText('Te damos la bienvenida a ExoticManager')
  await expect(title).toBeFocused()
  await expect(dialog.getByLabel('Empresa para el recorrido')).toContainText(companyName)
  expect((await state(page)).status).toBe('pending')
  await scan(page)
  await page.screenshot({ path: '../var/phase9-onboarding-welcome.png' })
  await dialog.getByRole('button', { name: 'Comenzar recorrido' }).click()
  await expect(title).toHaveText('Tu espacio de trabajo')
  await expect(page).toHaveURL(/\/businesses\/[^/]+\/summary$/)
  await expect(dialog.locator('.guide-highlight')).toBeVisible()
  expect((await state(page)).step).toBe('workspace')

  await dialog.getByRole('button', { name: 'Siguiente', exact: true }).click()
  await expect(title).toHaveText('Busca por identificador exacto')
  await dialog.getByRole('button', { name: 'Atrás', exact: true }).click()
  await expect(title).toHaveText('Tu espacio de trabajo')
  expect((await state(page)).step).toBe('workspace')
  await dialog.getByRole('button', { name: 'Siguiente', exact: true }).click()
  await expect(title).toHaveText('Busca por identificador exacto')
  await expect(dialog.locator('.guide-highlight')).toBeVisible()
  await page.screenshot({ path: '../var/phase9-onboarding-search.png' })
  await page.reload()
  await expect(title).toHaveText('Busca por identificador exacto')
  expect((await state(page)).step).toBe('search')
  await page.setViewportSize({ width: 320, height: 800 })
  await expect(dialog.locator('.guide-card')).toBeVisible()
  await expect.poll(async () => page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(321)
  for (let step = 0; step < 7; step++) {
    await page.keyboard.press('Tab')
    expect(await page.evaluate(() => !!document.querySelector('.guide-dialog')?.contains(document.activeElement))).toBeTruthy()
  }
  await scan(page)
  await page.screenshot({ path: '../var/phase9-onboarding-mobile.png' })
  await page.keyboard.press('Escape')
  await expect(dialog).toHaveCount(0)
  expect((await state(page)).status).toBe('paused')

  await page.setViewportSize({ width: 1280, height: 800 })
  await page.getByRole('button', { name: 'Cerrar sesión' }).click()
  await expect(page.getByRole('heading', { name: 'Iniciar sesión' })).toBeVisible()
  await signIn(page, username, password)
  await expect(page.getByRole('button', { name: 'Guía de inicio' })).toBeEnabled()
  await expect(dialog).toHaveCount(0)
  await page.getByRole('button', { name: 'Guía de inicio' }).click()
  await expect(title).toHaveText('Busca por identificador exacto')
  const steps = [
    ['Organiza tus catálogos', '/customers'],
    ['Sigue el ciclo de ventas', '/sales_orders'],
    ['Sigue el ciclo de compras', '/purchase_orders'],
    ['Consulta y mueve existencias', '/inventory_locations'],
    ['Gestiona bancos y tesorería', '/bank_and_cash_accounts'],
    ['Revisa la información contable', '/reports'],
    ['Todo listo para comenzar', '/summary'],
  ] as const
  for (const [heading, route] of steps) {
    await dialog.getByRole('button', { name: 'Siguiente', exact: true }).click()
    await expect(title).toHaveText(heading)
    await expect(page).toHaveURL(new RegExp(route + '$'))
    await expect(dialog.locator('.guide-highlight')).toBeVisible()
  }
  await scan(page)
  await dialog.getByRole('button', { name: 'Finalizar guía' }).click()
  await expect(dialog).toHaveCount(0)
  expect((await state(page)).status).toBe('completed')
  await page.reload()
  await expect(page.getByRole('button', { name: 'Guía de inicio' })).toBeEnabled()
  await expect(dialog).toHaveCount(0)
  await page.getByRole('button', { name: 'Guía de inicio' }).click()
  await expect(title).toHaveText('Te damos la bienvenida a ExoticManager')
  await dialog.getByRole('button', { name: 'Pausar guía' }).click()
  await expect(dialog).toHaveCount(0)
  expect((await state(page)).status).toBe('completed')
})

test('guía respeta permisos de consulta y permite omitir y reiniciar', async ({ page }) => {
  test.setTimeout(90000)
  test.skip(!process.env.E2E_GUIDE_VIEWER || !process.env.E2E_GUIDE_VIEWER_PASSWORD, 'Requiere un usuario nuevo de consulta.')
  const restrictedRequests: string[] = []
  page.on('request', request => {
    const url = new URL(request.url())
    if (/\/api\/v1\/businesses\/[^/]+\/(sales_orders|purchase_orders|inventory_locations|reports|bank_and_cash_accounts)\//.test(url.pathname))
      restrictedRequests.push(url.pathname)
  })
  await signIn(page, process.env.E2E_GUIDE_VIEWER, process.env.E2E_GUIDE_VIEWER_PASSWORD)
  const dialog = page.locator('dialog.guide-dialog[open]')
  const title = dialog.locator('#guide-title')
  await expect(title).toHaveText('Te damos la bienvenida a ExoticManager')
  await dialog.getByRole('button', { name: 'Omitir guía' }).click()
  await expect(dialog).toHaveCount(0)
  expect((await state(page)).status).toBe('skipped')
  await page.reload()
  await expect(page.getByRole('button', { name: 'Guía de inicio' })).toBeEnabled()
  await expect(dialog).toHaveCount(0)
  await page.getByRole('button', { name: 'Guía de inicio' }).click()
  await dialog.getByRole('button', { name: 'Comenzar recorrido' }).click()
  await expect(title).toHaveText('Tu espacio de trabajo')
  await dialog.getByRole('button', { name: 'Siguiente', exact: true }).click()
  await expect(title).toHaveText('Busca por identificador exacto')
  await dialog.getByRole('button', { name: 'Siguiente', exact: true }).click()
  await expect(title).toHaveText('Organiza tus catálogos')
  await expect(dialog.locator('#guide-description')).toContainText('consultar sus datos')
  await expect(page.locator('main .page-heading .primary')).toHaveCount(0)
  await dialog.getByRole('button', { name: 'Siguiente', exact: true }).click()
  await expect(title).toHaveText('Todo listo para comenzar')
  await dialog.getByRole('button', { name: 'Finalizar guía' }).click()
  await expect(dialog).toHaveCount(0)
  expect((await state(page)).status).toBe('completed')
  expect(restrictedRequests).toEqual([])
})


test('primer acceso sin empresas permite continuar después', async ({ page }) => {
  test.skip(!process.env.E2E_GUIDE_EMPTY || !process.env.E2E_GUIDE_EMPTY_PASSWORD, 'Requiere un usuario nuevo sin empresa.')
  await signIn(page, process.env.E2E_GUIDE_EMPTY, process.env.E2E_GUIDE_EMPTY_PASSWORD)
  const dialog = page.locator('dialog.guide-dialog[open]')
  await expect(dialog.locator('#guide-title')).toHaveText('Te damos la bienvenida a ExoticManager')
  await expect(dialog.getByText('Todavía no tienes empresas disponibles.', { exact: false })).toBeVisible()
  await expect(dialog.getByRole('button', { name: 'Comenzar recorrido' })).toBeDisabled()
  await dialog.getByRole('button', { name: 'Continuar después' }).click()
  await expect(dialog).toHaveCount(0)
  expect((await state(page)).status).toBe('paused')
  expect((await state(page)).business_id).toBeNull()
  await expect(page.getByText('No tienes empresas disponibles.', { exact: true })).toBeVisible()
})
