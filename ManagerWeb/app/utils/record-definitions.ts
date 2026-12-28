export interface SelectOption {
  label: string
  value: string
}
export type FormValues = Record<string, string>

export interface RecordField {
  key: string
  label: string
  section: string
  kind?: 'text' | 'textarea' | 'email' | 'decimal' | 'integer' | 'select' | 'multiple' | 'switch' | 'date'
  required?: boolean
  defaultValue?: string
  hint?: string
  placeholder?: string
  options?: SelectOption[]
  source?: string
  numeric?: boolean
  min?: number
  max?: number
  show?: (state: FormValues) => boolean
  excludeDescendants?: boolean
  customId?: string
  customBucket?: 'strings' | 'decimals' | 'dates' | 'booleans' | 'stringArrays'
  readOnly?: boolean
}

export interface RecordDefinition {
  resource: string
  label: string
  singular: string
  icon: string
  summary?: string
  fields: RecordField[]
  singleton?: boolean
  taxComponents?: boolean
}

const identification = 'Identificación'
const accounting = 'Información contable'
const preferences = 'Preferencias'
const contact = 'Contacto y direcciones'
const definition = (
  key: string,
  label: string,
  section: string,
  options: Partial<RecordField> = {}
): RecordField => ({ key, label, section, ...options })
const nameField = definition('name', 'Nombre', identification, { required: true })
const codeField = definition('code', 'Código', identification)
const inactiveField = definition('inactive', 'Inactivo', preferences, {
  kind: 'switch',
  hint: 'Ocultar este registro en las selecciones de nuevas operaciones.'
})
const positionField = definition('position', 'Posición', accounting, { kind: 'integer', defaultValue: '0' })
const currencyField = definition('currency', 'Moneda', accounting, {
  kind: 'select',
  source: 'foreign-currency',
  hint: 'Sin asignar utiliza la moneda base de la empresa.'
})
const divisionField = definition('division', 'División', accounting, { kind: 'select', source: 'division' })
const creditField = definition('creditLimit', 'Límite de crédito', accounting, {
  kind: 'decimal',
  defaultValue: '0',
  min: 0,
  hint: 'Un valor de cero indica crédito sin límite.'
})
const emailField = definition('email', 'Correo electrónico', contact, { kind: 'email' })

export const partners: Record<'customers' | 'suppliers', RecordDefinition> = {
  customers: {
    resource: 'customer',
    label: 'Clientes',
    singular: 'cliente',
    icon: 'i-lucide-users',
    fields: [
      nameField,
      codeField,
      emailField,
      definition('billingAddress', 'Dirección de facturación', contact, { kind: 'textarea' }),
      definition('deliveryAddress', 'Dirección de entrega', contact, { kind: 'textarea' }),
      currencyField,
      divisionField,
      creditField,
      definition('controlAccount', 'Cuenta de control', accounting, {
        kind: 'select',
        source: 'control-account-for-customers',
        hint: 'Sin asignar utiliza la cuenta de clientes predeterminada.'
      }),
      definition('hasDefaultDueDateDays', 'Plazo de pago predeterminado', preferences, { kind: 'switch' }),
      definition('defaultDueDateDays', 'Días de vencimiento', preferences, {
        kind: 'integer',
        required: true,
        min: 0,
        defaultValue: '0',
        show: (state) => state.hasDefaultDueDateDays === 'true'
      }),
      definition('hasDefaultHourlyRate', 'Tarifa horaria predeterminada', preferences, { kind: 'switch' }),
      definition('defaultHourlyRate', 'Tarifa por hora', preferences, {
        kind: 'decimal',
        min: 0,
        defaultValue: '0',
        show: (state) => state.hasDefaultHourlyRate === 'true'
      }),
      inactiveField
    ]
  },
  suppliers: {
    resource: 'supplier',
    label: 'Proveedores',
    singular: 'proveedor',
    icon: 'i-lucide-truck',
    fields: [
      nameField,
      codeField,
      emailField,
      definition('address', 'Dirección', contact, { kind: 'textarea' }),
      currencyField,
      divisionField,
      creditField,
      definition('controlAccount', 'Cuenta de control', accounting, {
        kind: 'select',
        source: 'control-account-for-suppliers',
        hint: 'Sin asignar utiliza la cuenta de proveedores predeterminada.'
      }),
      inactiveField
    ]
  }
}

// These are the standard group IDs published by Model.Master.ChartOfAccountGroups.
const balanceGroups = [
  { label: 'Activos', value: '4c05c221-ca57-4c7c-be62-115669302ed4' },
  { label: 'Pasivos', value: 'ed5a19f6-12c5-45cc-b4b7-4e79f7ef50bc' },
  { label: 'Patrimonio', value: '9275ff4c-4cff-41d0-b7b5-f31c783f03d8' }
]
const balanceGroupField = definition('group', 'Grupo del balance', accounting, {
  kind: 'select',
  source: 'balance-sheet-group',
  options: balanceGroups
})
const resultGroups = [
  { label: 'Ingresos', value: '95713fac-30d3-42e4-b536-dd7bc4f7a80e' },
  { label: 'Gastos', value: 'fd003045-876e-439e-b923-1904453f5c30' }
]
const cashFlow = [
  definition('cashFlowStatement', 'Clasificación de flujo de efectivo', accounting, {
    kind: 'select',
    numeric: true,
    defaultValue: '0',
    required: true,
    options: [
      { label: 'Operación', value: '0' },
      { label: 'Inversión', value: '1' },
      { label: 'Financiación', value: '2' },
      { label: 'Efectivo y equivalentes', value: '3' }
    ]
  }),
  definition('cashFlowStatementOperatingActivityGroup', 'Grupo operativo', accounting, {
    kind: 'select',
    source: 'cash-flow-statement-operating-activity-group',
    show: (state) => state.cashFlowStatement === '0'
  }),
  definition('cashFlowStatementInvestingActivityGroup', 'Grupo de inversión', accounting, {
    kind: 'select',
    source: 'cash-flow-statement-investing-activity-group',
    show: (state) => state.cashFlowStatement === '1'
  }),
  definition('cashFlowStatementFinancingActivityGroup', 'Grupo de financiación', accounting, {
    kind: 'select',
    source: 'cash-flow-statement-financing-activity-group',
    show: (state) => state.cashFlowStatement === '2'
  })
]
const accountDefaults = [
  definition('hasDefaultLineDescription', 'Descripción predeterminada', preferences, { kind: 'switch' }),
  definition('defaultLineDescription', 'Descripción de la línea', preferences, {
    kind: 'textarea',
    show: (state) => state.hasDefaultLineDescription === 'true'
  }),
  definition('hasDefaultTaxCode', 'Impuesto predeterminado', preferences, { kind: 'switch' }),
  definition('defaultTaxCode', 'Código de impuesto', preferences, {
    kind: 'select',
    source: 'tax-code',
    show: (state) => state.hasDefaultTaxCode === 'true'
  }),
  inactiveField
]
const currencyFields = [
  definition('code', 'Código de moneda', identification, {
    required: true,
    hint: 'Código ISO, por ejemplo COP o USD.'
  }),
  nameField,
  definition('prefix', 'Símbolo anterior', preferences),
  definition('suffix', 'Símbolo posterior', preferences),
  definition('decimalPlaces', 'Decimales', preferences, {
    kind: 'integer',
    min: 0,
    max: 28,
    placeholder: '2'
  })
]

export const catalogs: Record<string, RecordDefinition> = {
  'tax-code': {
    resource: 'tax-code',
    label: 'Impuestos',
    singular: 'impuesto',
    icon: 'i-lucide-percent',
    summary: 'Tasas fiscales y cuentas de contabilización.',
    taxComponents: true,
    fields: [
      nameField,
      definition('label', 'Etiqueta en documentos', identification),
      definition('taxRate', 'Tipo de impuesto', accounting, {
        kind: 'select',
        numeric: true,
        required: true,
        defaultValue: '2',
        options: [
          { label: 'Tasa cero', value: '0' },
          { label: 'Importe completo como impuesto', value: '1' },
          { label: 'Tasa personalizada', value: '2' }
        ]
      }),
      definition('type', 'Cálculo de tasa', accounting, {
        kind: 'select',
        numeric: true,
        required: true,
        defaultValue: '0',
        show: (state) => state.taxRate === '2',
        options: [
          { label: 'Tasa única', value: '0' },
          { label: 'Tasas múltiples', value: '1' }
        ]
      }),
      definition('rate', 'Tasa (%)', accounting, {
        kind: 'decimal',
        required: true,
        defaultValue: '0',
        show: (state) => state.taxRate === '2' && state.type === '0'
      }),
      definition('account', 'Cuenta de impuesto', accounting, {
        kind: 'select',
        source: 'balance-sheet-account',
        show: (state) => state.taxRate !== '0' && (state.taxRate !== '2' || state.type === '0')
      }),
      definition('reverseCharged', 'Inversión del sujeto pasivo', preferences, {
        kind: 'switch',
        show: (state) => state.taxRate === '2'
      }),
      definition('customSalesInvoiceTitle', 'Título personalizado de factura', preferences, {
        kind: 'switch'
      }),
      definition('salesInvoiceTitle', 'Título de factura', preferences, {
        show: (state) => state.customSalesInvoiceTitle === 'true'
      }),
      definition('customCreditNoteTitle', 'Título personalizado de nota de crédito', preferences, {
        kind: 'switch'
      }),
      definition('creditNoteTitle', 'Título de nota de crédito', preferences, {
        show: (state) => state.customCreditNoteTitle === 'true'
      }),
      inactiveField
    ]
  },
  'base-currency': {
    resource: 'base-currency',
    label: 'Moneda base',
    singular: 'moneda base',
    icon: 'i-lucide-wallet',
    summary: 'Moneda principal y formato de importes.',
    singleton: true,
    fields: currencyFields
  },
  'foreign-currency': {
    resource: 'foreign-currency',
    label: 'Monedas extranjeras',
    singular: 'moneda extranjera',
    icon: 'i-lucide-coins',
    summary: 'Divisas utilizadas en las operaciones.',
    fields: [...currencyFields, inactiveField]
  },
  'exchange-rate': {
    resource: 'exchange-rate',
    label: 'Tipos de cambio',
    singular: 'tipo de cambio',
    icon: 'i-lucide-arrow-left-right',
    summary: 'Tasas por fecha y moneda.',
    fields: [
      definition('date', 'Fecha', identification, { kind: 'date', required: true }),
      { ...currencyField, required: true, label: 'Moneda extranjera', hint: undefined },
      definition('exchangeRateValue', 'Tipo de cambio', accounting, {
        kind: 'decimal',
        required: true,
        defaultValue: '1',
        min: 0,
        hint: 'Una unidad de la moneda extranjera en moneda base, salvo si se invierte la tasa.'
      }),
      definition('exchangeRateIsInverse', 'Tasa invertida', accounting, { kind: 'switch' })
    ]
  },
  'balance-sheet-account': {
    resource: 'balance-sheet-account',
    label: 'Cuentas de balance',
    singular: 'cuenta de balance',
    icon: 'i-lucide-landmark',
    summary: 'Cuentas de activos, pasivos y patrimonio.',
    fields: [nameField, codeField, balanceGroupField, ...cashFlow, positionField, ...accountDefaults]
  },
  'profit-and-loss-statement-account': {
    resource: 'profit-and-loss-statement-account',
    label: 'Cuentas de resultados',
    singular: 'cuenta de resultados',
    icon: 'i-lucide-chart-column',
    summary: 'Cuentas de ingresos y gastos.',
    fields: [
      nameField,
      codeField,
      definition('group', 'Grupo de resultados', accounting, {
        kind: 'select',
        source: 'profit-and-loss-statement-group',
        options: resultGroups
      }),
      ...cashFlow,
      positionField,
      ...accountDefaults
    ]
  },
  'balance-sheet-group': {
    resource: 'balance-sheet-group',
    label: 'Grupos de balance',
    singular: 'grupo de balance',
    icon: 'i-lucide-folder-tree',
    summary: 'Jerarquía de cuentas patrimoniales.',
    fields: [
      nameField,
      { ...balanceGroupField, label: 'Grupo superior', excludeDescendants: true },
      positionField
    ]
  },
  'profit-and-loss-statement-group': {
    resource: 'profit-and-loss-statement-group',
    label: 'Grupos de resultados',
    singular: 'grupo de resultados',
    icon: 'i-lucide-folder-tree',
    summary: 'Jerarquía de ingresos y gastos.',
    fields: [
      nameField,
      definition('type', 'Tipo de grupo', accounting, {
        kind: 'select',
        numeric: true,
        required: true,
        defaultValue: '0',
        options: [
          { label: 'Ingresos', value: '0' },
          { label: 'Gastos', value: '1' },
          { label: 'Subgrupo', value: '2' }
        ]
      }),
      definition('group', 'Grupo superior', accounting, {
        kind: 'select',
        required: true,
        source: 'profit-and-loss-statement-group',
        show: (state) => state.type === '2',
        excludeDescendants: true
      }),
      positionField
    ]
  },
  division: {
    resource: 'division',
    label: 'Divisiones',
    singular: 'división',
    icon: 'i-lucide-network',
    summary: 'Segmentos y centros de gestión.',
    fields: [nameField, codeField, inactiveField]
  },
  'control-account-for-customers': {
    resource: 'control-account-for-customers',
    label: 'Cuentas de control de clientes',
    singular: 'cuenta de control de clientes',
    icon: 'i-lucide-users',
    summary: 'Clasificación contable de cuentas por cobrar.',
    fields: [
      nameField,
      codeField,
      balanceGroupField,
      definition('cashFlowStatementGroup', 'Grupo de flujo operativo', accounting, {
        kind: 'select',
        source: 'cash-flow-statement-operating-activity-group'
      }),
      positionField,
      inactiveField
    ]
  },
  'control-account-for-suppliers': {
    resource: 'control-account-for-suppliers',
    label: 'Cuentas de control de proveedores',
    singular: 'cuenta de control de proveedores',
    icon: 'i-lucide-truck',
    summary: 'Clasificación contable de cuentas por pagar.',
    fields: [
      nameField,
      codeField,
      balanceGroupField,
      definition('cashFlowStatementGroup', 'Grupo de flujo operativo', accounting, {
        kind: 'select',
        source: 'cash-flow-statement-operating-activity-group'
      }),
      positionField,
      inactiveField
    ]
  }
}
