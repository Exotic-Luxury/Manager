import { test, expect } from '@playwright/test'

const username = process.env.E2E_USERNAME ?? 'exotic_demo'
const password = process.env.EXOTIC_DEMO_PASSWORD
test('login, empresa, CRUD, búsqueda directa, navegación móvil y tiempo real', async ({ page }) => {
  if (!password) throw new Error('Configure EXOTIC_DEMO_PASSWORD.')
  const errors: string[] = []
  page.on('pageerror', error => errors.push(error.message))
  await page.goto('/')
  await page.getByLabel('Usuario', { exact: true }).fill(username)
  await page.getByLabel('Contraseña').fill(password)
  await page.getByRole('button', { name: 'Ingresar' }).click()
  await expect(page.getByRole('heading', { name: 'Empresas', exact: true })).toBeVisible()
  await page.getByRole('link', { name: /ExoticManager · Piloto/ }).click()
  await expect(page.getByRole('heading', { name: 'Resumen', exact: true })).toBeVisible()
  await expect(page.getByText('En vivo', { exact: true })).toBeVisible()
  await page.getByRole('navigation').getByRole('link', { name: 'Clientes', exact: true }).click()
  await page.getByRole('link', { name: 'Nuevo cliente' }).click()
  const suffix = crypto.randomUUID().slice(0, 8)
  const uniqueCode = 'BROWSER-' + suffix
  const customerName = 'Cliente navegador ' + suffix
  const updatedName = 'Cliente actualizado ' + suffix
  await page.getByLabel('Nombre *').fill(customerName)
  await page.getByLabel('Código', { exact: true }).fill(uniqueCode)
  await page.getByLabel('Correo electrónico').fill('prueba@example.test')
  await page.getByRole('button', { name: 'Guardar cliente' }).click()
  await expect(page.getByRole('link', { name: customerName, exact: true })).toBeVisible()
  await page.getByRole('link', { name: customerName, exact: true }).click()
  await page.reload()
  await expect(page.getByLabel('Código', { exact: true })).toHaveValue(uniqueCode)
  await page.getByLabel('Nombre *').fill(updatedName)
  await page.getByRole('button', { name: 'Guardar cliente' }).click()
  await expect(page.getByRole('link', { name: updatedName, exact: true })).toBeVisible()
  await page.getByLabel('Búsqueda global').fill('INV-001')
  await page.getByRole('button', { name: 'Buscar', exact: true }).first().click()
  await expect(page.getByRole('heading', { name: 'Buscar registros' })).toBeVisible()
  await expect(page.getByRole('cell', { name: 'INV-001 Código de artículo' })).toBeVisible()
  await page.getByLabel('Identificador', { exact: true }).fill('INV-00')
  await page.getByRole('combobox', { name: 'Campo', exact: true }).selectOption('item_code')
  await page.getByRole('button', { name: 'Buscar', exact: true }).last().click()
  await expect(page.getByText('No se encontraron coincidencias exactas.')).toBeVisible()
  await page.getByLabel('Búsqueda global').fill('FV-001')
  await page.getByRole('button', { name: 'Buscar', exact: true }).first().click()
  await expect(page.getByRole('cell', { name: 'FV-001 Referencia' })).toBeVisible()
  await page.getByRole('link', { name: 'FV-001', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'FV-001', exact: true })).toBeVisible()
  await page.setViewportSize({ width: 390, height: 844 })
  await page.getByRole('button', { name: 'Abrir menú' }).click()
  await page.getByRole('navigation').getByRole('link', { name: 'Clientes', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Clientes' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Abrir menú' })).toBeVisible()
  await page.getByLabel('Código exacto').fill(uniqueCode)
  await page.getByRole('button', { name: 'Buscar', exact: true }).last().click()
  await page.getByRole('link', { name: updatedName, exact: true }).click()
  page.once('dialog', dialog => dialog.accept())
  await page.getByRole('button', { name: 'Eliminar' }).click()
  await expect(page.getByRole('heading', { name: 'Clientes' })).toBeVisible()
  await page.getByRole('button', { name: 'Abrir menú' }).click()
  await page.getByRole('button', { name: 'Cerrar sesión' }).click()
  await expect(page.getByRole('heading', { name: 'Iniciar sesión' })).toBeVisible()
  expect(errors).toEqual([])
})

test('recibe cambios escritos por otra instancia ASGI', async ({ page }) => {
  const second = process.env.E2E_SECOND_BASE_URL
  test.skip(!second, 'Requiere una segunda instancia ASGI.')
  if (!password || !second) throw new Error('Configure el entorno de prueba.')
  await page.goto('/')
  await page.getByLabel('Usuario', { exact: true }).fill(username)
  await page.getByLabel('Contraseña').fill(password)
  await page.getByRole('button', { name: 'Ingresar' }).click()
  await page.getByRole('link', { name: /ExoticManager · Piloto/ }).click()
  await expect(page.getByText('En vivo', { exact: true })).toBeVisible()
  await page.screenshot({ path: '../var/phase1-summary.png', fullPage: true })
  await page.getByRole('navigation').getByRole('link', { name: 'Clientes', exact: true }).click()
  const business = page.url().match(/businesses\/([^/]+)/)?.[1]
  const csrf = (await page.context().cookies()).find(cookie => cookie.name === 'csrftoken')?.value
  const name = 'Evento entre instancias ' + crypto.randomUUID().slice(0, 8)
  const response = await page.request.post(second + '/api/v1/businesses/' + business + '/customers/', {
    headers: { 'X-CSRFToken': csrf ?? '', Origin: new URL(page.url()).origin }, data: { name, code: 'REALTIME-DEMO' },
  })
  expect(response.status()).toBe(201)
  const result = await response.json() as { id: string; version: number }
  try { await expect(page.getByRole('link', { name, exact: true })).toBeVisible({ timeout: 10000 }) }
  finally {
    await page.request.delete(second + '/api/v1/businesses/' + business + '/customers/' + result.id + '/', {
      headers: { 'X-CSRFToken': csrf ?? '', Origin: new URL(page.url()).origin, 'If-Match': `"${result.version}"` },
    })
  }
})
