import type { Module } from '../shared/api'
import type { components } from '../shared/generated'

export type GuideStepId = components['schemas']['GuideProgressOutput']['step']

export type GuideStep = {
  id: GuideStepId
  title: string
  description: string
  anchor?: string
  resource?: string
}

export const welcomeStep: GuideStep = {
  id: 'welcome',
  title: 'Te damos la bienvenida a ExoticManager',
  description: 'Explora tu espacio de trabajo en unos minutos. Te mostraremos cómo encontrar información y gestionar las operaciones a las que tienes acceso.',
  anchor: '[data-guide="companies"]',
}

const heading = '#workspace-content .page-heading'

export function guideSteps(modules: Module[]): GuideStep[] {
  if (!modules.length) return [welcomeStep]

  const find = (...codes: string[]) => codes.map(code => modules.find(module => module.code === code)).find(Boolean)
  const landing = find('summary') ?? modules[0]
  const steps: GuideStep[] = [
    welcomeStep,
    {
      id: 'workspace',
      title: 'Tu espacio de trabajo',
      description: 'Usa el selector Empresa para cambiar de organización. El menú agrupa los módulos por actividad y muestra los que tienes autorizados. En el móvil, abre el menú con el botón superior.',
      anchor: '[data-guide="navigation"], [data-guide="mobile-menu"]',
      resource: landing.code,
    },
    {
      id: 'search',
      title: 'Busca por identificador exacto',
      description: 'Escribe el código de un cliente, el código de artículo de un producto o la referencia de una orden o factura. Buscar devuelve las coincidencias exactas en tus módulos disponibles.',
      anchor: '[data-guide="global-search"]',
      resource: landing.code,
    },
  ]

  const catalogs = find('customers', 'suppliers', 'non_inventory_items')
  if (catalogs) {
    steps.push({
      id: 'catalogs', title: 'Organiza tus catálogos',
      description: catalogs.can_edit
        ? 'Abre un registro para revisar sus datos o utiliza el botón de creación para agregar uno. Asigna códigos únicos y reconocibles en tu operación para encontrarlo rápidamente.'
        : 'Abre los registros para consultar sus datos. Utiliza los filtros de código exacto para localizar un registro específico.',
      anchor: heading, resource: catalogs.code,
    })
  }

  const sales = find('sales_orders', 'sales_quotes', 'sales_invoices')
  if (sales) steps.push(commercialStep('sales', sales, modules, 'venta'))

  const purchases = find('purchase_orders', 'purchase_quotes', 'purchase_invoices')
  if (purchases) steps.push(commercialStep('purchases', purchases, modules, 'compra'))

  const inventory = find('inventory_locations', 'goods_receipts', 'delivery_notes', 'inventory_transfers', 'inventory_items')
  if (inventory) {
    steps.push({
      id: 'inventory', title: 'Consulta y mueve existencias',
      description: inventory.code === 'inventory_locations'
        ? 'Selecciona un almacén, una fecha y, si lo necesitas, un código de artículo. En Historial de existencias puedes seguir las entradas, salidas y reversos hasta su documento de origen autorizado.' + (modules.some(module => module.code === 'inventory_items') ? ' En Productos de inventario, la pestaña Valoración muestra cantidades propias y costo en moneda base.' : '')
        : inventory.code === 'inventory_items'
          ? 'Consulta los productos por su código de artículo y abre un registro para revisar sus datos de inventario.'
          : inventory.can_edit
            ? 'Crea el borrador del movimiento con los productos y sus cantidades. Confírmalo después de recibir, entregar o trasladar la mercancía.'
            : 'Consulta los movimientos físicos por referencia y estado, y abre el documento para ver sus cantidades.',
      anchor: heading, resource: inventory.code,
    })
  }

  const treasury = find('bank_and_cash_accounts', 'inter_account_transfers', 'bank_reconciliations', 'receipts', 'payments')
  if (treasury) {
    steps.push({
      id: 'treasury', title: 'Gestiona bancos y tesorería',
      description: treasury.code === 'bank_and_cash_accounts'
        ? 'Consulta las cuentas de bancos y caja. La sección Movimientos permite revisar entradas, salidas y saldos por fecha.' + (find('inter_account_transfers') ? ' Usa Transferencias entre cuentas para mover fondos.' : '') + (find('bank_reconciliations') ? ' Usa Conciliaciones bancarias para verificar los extractos.' : '')
        : treasury.code === 'inter_account_transfers'
          ? 'Consulta las transferencias entre bancos y cajas y sus asientos contables.'
          : treasury.code === 'bank_reconciliations'
          ? 'Consulta los extractos conciliados y sus movimientos pendientes.'
          : treasury.can_edit
          ? 'Registra un borrador de tesorería, selecciona la cuenta de origen y asigna las facturas correspondientes. Revisa el importe antes de contabilizar.'
          : 'Consulta los movimientos de tesorería y abre cada documento para revisar sus asignaciones y valores.',
      anchor: heading, resource: treasury.code,
    })
  }

  const reports = find('reports', 'ledger', 'journal_entries')
  if (reports) {
    steps.push({
      id: 'reports', title: 'Revisa la información contable',
      description: reports.code === 'reports'
        ? 'Selecciona un informe, configura el período y los filtros, y pulsa Consultar. Desde los importes y las cuentas disponibles puedes acceder al detalle correspondiente.'
        : reports.code === 'ledger'
          ? 'El plan de cuentas organiza las cuentas contables. Usa Libro mayor y Balance de comprobación para revisar los movimientos y sus saldos.'
          : 'Abre los asientos para revisar las partidas de débito y crédito y su estado.',
      anchor: heading, resource: reports.code,
    })
  }

  steps.push({
    id: 'finish', title: 'Todo listo para comenzar',
    description: 'Ya conoces los puntos de entrada a tu trabajo diario. Puedes volver a abrir esta guía cuando lo necesites desde el botón Guía de inicio.',
    anchor: '[data-guide="help"]', resource: landing.code,
  })
  return steps
}

function commercialStep(id: 'sales' | 'purchases', module: Module, modules: Module[], side: 'venta' | 'compra'): GuideStep {
  const prefix = side === 'venta' ? 'sales' : 'purchase'
  const stages = [
    { code: prefix + '_quotes', name: 'cotización' },
    { code: prefix + '_orders', name: 'orden' },
    { code: prefix + '_invoices', name: 'factura' },
  ].filter(stage => modules.some(grant => grant.code === stage.code))
  const flow = stages.length > 1 ? ' El flujo vincula ' + stages.map(stage => stage.name).join(', ') + ' según tus permisos.' : ''
  return {
    id, title: side === 'venta' ? 'Sigue el ciclo de ventas' : 'Sigue el ciclo de compras',
    description: (module.can_edit
      ? 'Crea un documento, guárdalo como borrador y revisa sus líneas antes de emitirlo o contabilizarlo según el tipo. Abre un documento emitido para consultar sus pendientes.'
      : 'Consulta los documentos por referencia, fecha o estado. Abre cada documento para ver sus líneas, pendientes y registros vinculados.') + flow,
    anchor: heading, resource: module.code,
  }
}
