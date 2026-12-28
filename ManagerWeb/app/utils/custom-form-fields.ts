import type { ManagerItem, ManagerRecord } from '#shared/types/manager'
import type { RecordField } from './record-definitions'

const placements: Record<string, string> = {
  customer: 'ec37c11e-2b67-49c6-8a58-6eccb7dd75ee',
  supplier: '6d2dc48d-2053-4e45-8330-285ebd431242',
  'tax-code': '7f368d97-8b7f-4b39-b156-dc66afd9496a'
}

const types = {
  'text-custom-field': { kind: 'text', bucket: 'strings' },
  'number-custom-field': { kind: 'decimal', bucket: 'decimals' },
  'date-custom-field': { kind: 'date', bucket: 'dates' },
  'checkbox-custom-field': { kind: 'switch', bucket: 'booleans' },
  'multiple-value-custom-field': { kind: 'multiple', bucket: 'stringArrays' }
} as const

export function customFieldSources(resource: string) {
  return placements[resource] ? Object.keys(types) : []
}

export function asRecord(value: unknown): ManagerRecord {
  return value && typeof value === 'object' && !Array.isArray(value) ? (value as ManagerRecord) : {}
}

export function customFieldsFor(resource: string, catalogs: Record<string, ManagerItem[]>): RecordField[] {
  const placement = placements[resource]
  if (!placement) return []

  return Object.entries(types)
    .flatMap(([source, type]) =>
      (catalogs[source] ?? [])
        .filter(
          ({ item }) => !item.inactive && Array.isArray(item.placement) && item.placement.includes(placement)
        )
        .map(({ item, key }) => {
          const field: RecordField = {
            key: `custom_${key}`,
            customId: key,
            customBucket: type.bucket,
            label: String(item.name || 'Campo personalizado'),
            section: 'Campos personalizados',
            kind: type.kind,
            hint: typeof item.description === 'string' ? item.description : undefined,
            readOnly: item.lockedForManualEditing === true
          }
          if (source === 'text-custom-field' && String(item.type) === '1') field.kind = 'textarea'
          if (source === 'text-custom-field' && String(item.type) === '2') {
            field.kind = 'select'
            field.options = String(item.optionsForDropdownList ?? '')
              .split(/\r?\n/)
              .map((value) => value.trim())
              .filter(Boolean)
              .map((value) => ({ label: value, value }))
          }
          if (source === 'multiple-value-custom-field' && Array.isArray(item.options)) {
            field.options = item.options
              .map((option) => asRecord(option).value)
              .filter((value): value is string => typeof value === 'string' && value.length > 0)
              .map((value) => ({ label: value, value }))
          }
          return { field, position: Number(item.position ?? 0) }
        })
    )
    .sort((a, b) => a.position - b.position || a.field.label.localeCompare(b.field.label, 'es'))
    .map((entry) => entry.field)
}

export function recordFieldValue(record: ManagerRecord, field: RecordField): unknown {
  if (field.customBucket && field.customId)
    return asRecord(asRecord(record.customFields2)[field.customBucket])[field.customId]
  return record[field.key]
}

export function assignRecordField(record: ManagerRecord, field: RecordField, value: unknown) {
  if (!field.customBucket || !field.customId) {
    record[field.key] = value
    return
  }
  const custom = asRecord(record.customFields2)
  const bucket = asRecord(custom[field.customBucket])
  record.customFields2 = { ...custom, [field.customBucket]: { ...bucket, [field.customId]: value } }
}
