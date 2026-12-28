import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { once } from 'node:events'
import { mkdtemp, rm, access } from 'node:fs/promises'
import { createServer } from 'node:net'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'

const dll = fileURLToPath(new URL('../../ManagerServer/bin/Debug/net10.0/ManagerServer.dll', import.meta.url))
await access(dll).catch(() => { throw new Error('Compila primero: dotnet build ../ManagerServer/ManagerServer.csproj') })

let passed = 0
function check(description, actual, expected) {
  assert.deepEqual(actual, expected, description)
  passed++
  console.log(`OK   ${description}`)
}

async function freePort() {
  const listener = createServer()
  listener.listen(0, '127.0.0.1')
  await once(listener, 'listening')
  const port = listener.address().port
  await new Promise(resolve => listener.close(resolve))
  return port
}

async function withServer(edition, run) {
  const data = await mkdtemp(join(tmpdir(), `manager-api-${edition}-`))
  const port = await freePort()
  const origin = `http://127.0.0.1:${port}`
  const server = spawn('dotnet', [dll, '--urls', origin, '--path', data, ...(edition === 'desktop' ? ['--edition=desktop'] : [])], { stdio: ['ignore', 'pipe', 'pipe'] })
  let log = ''
  for (const stream of [server.stdout, server.stderr]) stream.on('data', chunk => { log = (log + chunk).slice(-12000) })
  const exited = once(server, 'exit')
  try {
    const deadline = Date.now() + 25000
    while (true) {
      const response = await fetch(`${origin}/api4`, { signal: AbortSignal.timeout(1500) }).catch(() => null)
      if (response?.status === 200 || response?.status === 401) break
      if (Date.now() >= deadline || server.exitCode !== null) throw new Error(`ManagerServer no inició: ${log}`)
      await new Promise(resolve => setTimeout(resolve, 200))
    }
    await run(origin)
  } finally {
    if (server.exitCode === null && server.signalCode === null) {
      server.kill('SIGTERM')
      const timer = setTimeout(() => server.kill('SIGKILL'), 5000)
      await exited
      clearTimeout(timer)
    }
    await rm(data, { recursive: true, force: true })
  }
}

function client(origin) {
  let cookie = ''
  return {
    async request(path, { method = 'GET', body, headers = {} } = {}) {
      const response = await fetch(new URL(path, origin), {
        method,
        headers: { ...(cookie ? { Cookie: cookie } : {}), ...(body && !(body instanceof URLSearchParams) ? { 'Content-Type': 'application/json' } : {}), ...headers },
        body: body instanceof URLSearchParams ? body : body === undefined ? undefined : JSON.stringify(body),
        redirect: 'manual',
        signal: AbortSignal.timeout(15000)
      })
      const session = response.headers.getSetCookie().find(value => value.startsWith('session='))
      if (session) cookie = session.split(';')[0]
      const text = await response.text()
      let value = null
      if (text) {
        try { value = JSON.parse(text) } catch { value = text }
      }
      return { status: response.status, value, location: response.headers.get('location') }
    },
    clearSession() { cookie = '' }
  }
}

function resource(path, business, extra = {}) {
  return `/api4/${path}?${new URLSearchParams({ business, ...extra })}`
}
function table(path, business, extra = {}) {
  return { path: `/api2/${path}?${new URLSearchParams(extra)}`, options: { headers: { 'Manager-Business': encodeURIComponent(business) } } }
}

async function create(api, kind, business, value) {
  const result = await api.request(`/api4/${kind}`, { method: 'POST', body: { business, value } })
  assert.equal(result.status, 200, `Crear fixture ${kind}`)
  assert.match(result.value, /^[a-f\d-]{36}$/i)
  return result.value
}

async function desktop(origin) {
  const api = client(origin)
  const business = 'Prueba de integración Ñ'
  const root = await api.request('/api4')
  check('Desktop: descubrimiento de recursos', root.value._links.businesses.href, '/api4/businesses')
  check('Desktop: directorio inicialmente vacío', (await api.request('/api4/businesses')).value.businesses, [])
  check('Crear empresa de prueba', (await api.request('/api4/business', { method: 'POST', body: { name: business } })).value, true)
  const companies = await api.request('/api4/businesses')
  check('Empresa con caracteres Unicode', companies.value.businesses[0].name, business)
  const tabs = await api.request(companies.value.businesses[0]._links.tabs.href)
  check('Enlaces opacos de módulos', Boolean(tabs.value._links.customers.href), true)
  check('Empresa requerida (400)', (await api.request('/api4/customer-batch')).status, 400)
  check('Ruta inexistente (404)', (await api.request('/api4/unknown-operation')).status, 404)

  for (const operation of ['get-default', 'get-businesses', 'get-tabs', 'get-customer', 'get-customer-batch', 'post-customer', 'put-customer', 'delete-customer', 'get-base-currency', 'get-sales-invoice-view']) {
    const schema = await api.request(`/openapi/${operation}.json`)
    assert.equal(schema.status, 200)
    assert.equal(Object.keys(schema.value.paths).length, 1)
  }
  check('OpenAPI individual de 10 operaciones', true, true)

  const customers = []
  for (let index = 0; index < 55; index++) {
    customers.push(await create(api, 'customer', business, { name: `Cliente ${String(index).padStart(2, '0')}`, code: `C${index}`, email: `test${index}@example.test` }))
  }
  check('Paginación v4 predeterminada: 50', (await api.request(resource('customer-batch', business))).value.items.length, 50)
  check('Paginación v4: página siguiente', (await api.request(resource('customer-batch', business, { skip: '50', pageSize: '10' }))).value.items.length, 5)
  const onlyKey = await api.request(resource('customer-batch', business, { keys: customers[0] }))
  check('Filtro Keys de v4 devuelve únicamente el GUID solicitado', [onlyKey.value.items.map(item => item.key), onlyKey.value.totalRecords], [[customers[0]], 1])
  check('El enlace self conserva la clave de objeto', (await api.request(onlyKey.value.items[0]._links.self.href)).value.key, customers[0])
  check('Total previo a la paginación', (await api.request(resource('customer-batch', business, { pageSize: '2' }))).value.totalRecords, 55)

  const customersTable = table('customers', business, { skip: '0', pageSize: '10', term: 'Cliente 54', fields: 'Code,Name,EmailAddress,AccountsReceivable,Status' })
  const filtered = await api.request(customersTable.path, customersTable.options)
  check('API v2: búsqueda sobre toda la colección y total', [filtered.value.totalRecords, filtered.value.customers[0].name], [1, 'Cliente 54'])
  const data = await api.request(resource('customer', business, { key: customers[0] }))
  check('Leer cliente por GUID', data.value.name, 'Cliente 00')
  check('Actualizar cliente con objeto completo', (await api.request('/api4/customer', { method: 'PUT', body: { business, key: customers[0], value: { ...data.value, name: 'Cliente actualizado' } } })).value, true)
  const updated = await api.request(resource('customer', business, { key: customers[0] }))
  check('Lectura posterior conserva propiedades no editadas', [updated.value.name, updated.value.email], ['Cliente actualizado', 'test0@example.test'])
  check('PUT con versión desactualizada se rechaza', (await api.request('/api4/customer', { method: 'PUT', body: { business, key: customers[0], expectedTimestamp: 0, value: { name: 'Versión antigua' } } })).status, 400)
  check('La actualización rechazada conserva el registro', (await api.request(resource('customer', business, { key: customers[0] }))).value.name, 'Cliente actualizado')
  check('Borrar cliente descartable', (await api.request(resource('customer', business, { key: customers[54] }), { method: 'DELETE' })).value, true)
  check('Cliente eliminado deja de existir', (await api.request(resource('customer', business, { key: customers[54] }))).value, null)
  const customerPrototype = 'ec37c11e-2b67-49c6-8a58-6eccb7dd75ee'
  check('Configurar valores predeterminados de cliente', (await api.request('/api4/customer', { method: 'PUT', body: { business, key: customerPrototype, value: { creditLimit: 250, hasDefaultDueDateDays: true, defaultDueDateDays: 30 } } })).status, 200)
  const customerActions = await api.request(resource('customer-batch', business, { pageSize: '0' }))
  check('Enlace de valores predeterminados de cliente', Boolean(customerActions.value._links.defaults?.href), true)
  check('Leer valores predeterminados de cliente', (await api.request(customerActions.value._links.defaults.href)).value.defaultDueDateDays, 30)

  const account = await create(api, 'profit-and-loss-statement-account', business, { name: 'Servicios' })
  const invoiceValue = { customer: customers[0], issueDate: '2026-01-10T00:00:00', reference: 'FV-01', hasLineDescription: true, lines: [{ account, qty: 2, salesUnitPrice: 150.25, lineDescription: 'Servicio' }] }
  const invoice = await create(api, 'sales-invoice', business, invoiceValue)
  const anotherInvoice = await create(api, 'sales-invoice', business, { ...invoiceValue, reference: 'FV-02', customer: customers[1] })
  const batch = await api.request(resource('sales-invoice-batch', business, { pageSize: '1' }))
  const otherCustomer = batch.value.items[0].key === invoice ? customers[1] : customers[0]
  const filteredInvoices = await api.request(resource('sales-invoice-batch', business, { pageSize: '1', customer: otherCustomer }))
  check('El filtro de cliente se aplica antes de paginar facturas v4', [filteredInvoices.value.items.length, filteredInvoices.value.totalRecords], [1, 1])
  const view = await api.request(resource('sales-invoice-view', business, { key: invoice, language: 'es' }))
  check('Vista tipada en español', view.value.title, 'Factura')
  check('Total de factura calculado por ManagerServer', view.value.table.totals.find(total => total.key === 'Total').number, 300.5)
  const invoicesTable = table('sales-invoices', business, { fields: 'Reference,InvoiceAmount,BalanceDue,Status', term: 'FV-01' })
  const invoiceRows = await api.request(invoicesTable.path, invoicesTable.options)
  check('API v2 y vista v4 coinciden en el importe', invoiceRows.value.salesInvoices[0].invoiceAmount.value, 300.5)

  const lock = await api.request('/api4/lock-date', { method: 'PUT', body: { business, value: { lockAccountingPeriods: true, date: '2026-01-31T00:00:00' } } })
  check('Fecha de bloqueo configurada', lock.status, 200)
  const q = new URL(tabs.value._links.self.href, origin).searchParams.get('q')
  const legacy = await api.request(`/sales-invoice-form?${q}`, { method: 'POST', body: new URLSearchParams({ 'febb4049-dcdb-4c7a-a395-4b71da72a85b': JSON.stringify({ ...invoiceValue, reference: 'BLOQUEO' }) }) })
  check('Formulario original rechaza factura en período cerrado', legacy.status, 400)
  const modern = await api.request('/api4/sales-invoice', { method: 'POST', body: { business, value: { ...invoiceValue, reference: 'BLOQUEO' } } })
  check('API v4 respeta el bloqueo contable al crear facturas', modern.status, 400)
  const lockedInvoice = (await api.request(resource('sales-invoice', business, { key: invoice }))).value
  check('Editar información sin modificar los asientos cerrados', (await api.request('/api4/sales-invoice', { method: 'PUT', body: { business, key: invoice, value: { ...lockedInvoice, billingAddress: 'Nueva dirección' } } })).status, 200)
  check('Mover una factura cerrada a un período abierto se rechaza', (await api.request('/api4/sales-invoice', { method: 'PUT', body: { business, key: invoice, value: { ...lockedInvoice, issueDate: '2026-02-01T00:00:00' } } })).status, 400)
  check('Borrar factura en período cerrado se rechaza', (await api.request(resource('sales-invoice', business, { key: invoice }), { method: 'DELETE' })).status, 400)
  check('Un lote mixto se rechaza completamente', (await api.request('/api4/sales-invoice-batch', { method: 'POST', body: { business, values: [{ ...invoiceValue, issueDate: '2026-02-01T00:00:00' }, invoiceValue] } })).status, 400)
  check('No se persistió la factura abierta del lote rechazado', (await api.request(resource('sales-invoice-batch', business))).value.totalRecords, 2)
  check('PUT de cliente con GUID de factura se rechaza', (await api.request('/api4/customer', { method: 'PUT', body: { business, key: anotherInvoice, value: { name: 'Incorrecto' } } })).status, 400)
  const mismatchedDelete = await api.request(resource('customer', business, { key: anotherInvoice }), { method: 'DELETE' })
  const stillExists = await api.request(resource('sales-invoice', business, { key: anotherInvoice }))
  check('DELETE customer no permite borrar un GUID de factura', [mismatchedDelete.status, stillExists.value?.key], [400, anotherInvoice])
  check('PUT batch tampoco elimina objetos de otro tipo', (await api.request('/api4/customer-batch', { method: 'PUT', body: { business, values: [{ key: anotherInvoice, value: null }] } })).status, 400)
  check('PUT de cliente inexistente se rechaza', (await api.request('/api4/customer', { method: 'PUT', body: { business, key: crypto.randomUUID(), value: { name: 'No existe' } } })).status, 400)

  const supplier = await create(api, 'supplier', business, { name: 'Proveedor de prueba', address: 'Dirección', email: 'proveedor@example.test' })
  check('Proveedor: lectura por GUID', (await api.request(resource('supplier', business, { key: supplier }))).value.email, 'proveedor@example.test')
  const tax = await create(api, 'tax-code', business, { name: 'IVA de prueba', taxRate: 2, type: 0, rate: 19 })
  check('Catálogo fiscal: tasa almacenada', (await api.request(resource('tax-code', business, { key: tax }))).value.rate, 19)
  const currency = await create(api, 'foreign-currency', business, { name: 'Dólar de prueba', code: 'USD', decimalPlaces: 2 })
  check('Catálogo de monedas: código almacenado', (await api.request(resource('foreign-currency', business, { key: currency }))).value.code, 'USD')
  const group = await create(api, 'profit-and-loss-statement-group', business, { name: 'Ingresos de prueba', type: 0, position: 1 })
  const ledger = await create(api, 'profit-and-loss-statement-account', business, { name: 'Ingresos de prueba', group, code: '4100', hasDefaultTaxCode: true, defaultTaxCode: tax })
  const ledgerValue = (await api.request(resource('profit-and-loss-statement-account', business, { key: ledger }))).value
  check('Plan de cuentas: grupo e impuesto se conservan', [ledgerValue.group, ledgerValue.defaultTaxCode], [group, tax])
}

async function server(origin) {
  const api = client(origin)
  const password = crypto.randomUUID()
  const business = 'Empresa autorizada Ñ'
  const other = 'Empresa ajena'
  check('Server: sin sesión devuelve 401', (await api.request('/api4')).status, 401)
  const login = await api.request('/login', { method: 'POST', body: new URLSearchParams({ Username: 'administrator' }) })
  check('Primer acceso de administrador', login.location, '/create-password')
  const created = await api.request(login.location, { method: 'POST', body: new URLSearchParams({ Password: password, ConfirmPassword: password }) })
  check('Crear contraseña y sesión original', created.status, 302)
  check('Cookie autenticada válida para API v4', (await api.request('/api4')).status, 200)
  for (const name of [business, other]) check(`Administrador crea ${name}`, (await api.request('/api4/business', { method: 'POST', body: { name } })).status, 200)
  const customer = await create(api, 'customer', business, { name: 'Cliente lector' })
  const account = await create(api, 'profit-and-loss-statement-account', business, { name: 'Servicios' })
  const invoice = await create(api, 'sales-invoice', business, { customer, reference: 'R-01', issueDate: '2026-01-10T00:00:00', lines: [{ account, qty: 1, salesUnitPrice: 100 }] })

  const user = await api.request('/user-form', { method: 'POST', body: new URLSearchParams({ Username: 'lector', Name: 'Lector', Password: password, Type: 'Restricted', Businesses: Buffer.from(business).toString('base64') }) })
  check('Alta de usuario restringido mediante formulario existente', user.location, '/users')
  await create(api, 'user-permissions', business, { username: 'lector', accessType: 0, namespaces: { Customers: true }, namespaces2: { Customers: 3 } })
  const reader = client(origin)
  const loginReader = await reader.request('/login', { method: 'POST', body: new URLSearchParams({ Username: 'lector' }) })
  check('Login de lector redirige a contraseña', loginReader.location.startsWith('/login-password?'), true)
  await reader.request(loginReader.location, { method: 'POST', body: new URLSearchParams({ Password: password, Issuer: 'localhost' }) })
  const readerCompanies = await reader.request('/api4/businesses')
  check('Empresas visibles para lector', readerCompanies.value.businesses.map(item => item.name), [business])
  check('Lector puede consultar clientes', (await reader.request(resource('customer', business, { key: customer }))).status, 200)
  check('Lector no puede crear clientes (403)', (await reader.request('/api4/customer', { method: 'POST', body: { business, value: { name: 'Denegado' } } })).status, 403)
  check('Acceso a empresa ajena (403)', (await reader.request(resource('customer-batch', other))).status, 403)
  check('Vista tipada de factura denegada (403)', (await reader.request(resource('sales-invoice-view', business, { key: invoice }))).status, 403)
  const genericView = await reader.request(resource('view-v1', business, { key: invoice }))
  check('Vista genérica v4 aplica el permiso de facturas', genericView.status, 403)
  check('Vista genérica con handler explícito aplica el permiso de facturas', (await reader.request(resource('view-v1', business, { key: invoice, handler: 'ManagerServer.Api.Businesses.Business.SalesInvoices.GetSalesInvoiceView' }))).status, 403)
  check('Vista genérica permitida para administrador', (await api.request(resource('view-v1', business, { key: invoice }))).status, 200)
  const readerBatch = await reader.request(resource('customer-batch', business, { keys: customer }))
  check('Acciones de escritura ausentes para lector', [Object.keys(readerBatch.value._actions), Object.keys(readerBatch.value.items[0]._actions)], [[], []])
  const listing = table('customers', business)
  check('Lector puede utilizar listado legado de clientes', (await reader.request(listing.path, listing.options)).status, 200)
  const forbiddenListing = table('sales-invoices', business)
  check('Listado legado no autorizado responde 401', (await reader.request(forbiddenListing.path, forbiddenListing.options)).status, 401)
  const forbiddenCompany = await reader.request('/api4/business', { method: 'POST', body: { name: 'Creación no autorizada' } })
  check('Usuario restringido no puede crear empresa', forbiddenCompany.status, 403)
  check('Acción crear empresa ausente para lector', Object.keys(readerCompanies.value._actions), [])
  check('Logout original redirige', (await reader.request('/logout')).status, 302)
  check('Sesión de navegador queda sin acceso tras logout', (await reader.request('/api4')).status, 401)
}

await withServer('desktop', desktop)
await withServer('server', server)
console.log(`\n${passed} comprobaciones correctas; las seis diferencias de la fase 0 están cubiertas.`)
