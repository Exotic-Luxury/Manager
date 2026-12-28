<script setup lang="ts">
import { LosslessNumber } from 'lossless-json'
import type { FormError } from '@nuxt/ui'
import type { ManagerItem, ManagerRecord } from '#shared/types/manager'
import type { FormValues, RecordDefinition, RecordField, SelectOption } from '~/utils/record-definitions'
import { deleteRecord, getRecordForm, listCatalog, managerErrorMessage, saveRecord } from '~/services/manager'
import {
  assignRecordField,
  customFieldsFor,
  customFieldSources,
  recordFieldValue
} from '~/utils/custom-form-fields'

const props = defineProps<{
  business: string
  definition: RecordDefinition
  recordKey?: string
  back: string
}>()
const toast = useToast()
const state = reactive<FormValues>({})
const original = shallowRef<ManagerRecord>({})
const lookups = shallowRef<Record<string, ManagerItem[]>>({})
const lookupErrors = ref<string[]>([])
const loading = ref(true)
const loadError = shallowRef<unknown>()
const saveError = ref('')
const saving = ref(false)
const deleting = ref(false)
const canEdit = ref(false)
const canDelete = ref(false)
const confirmDelete = ref(false)
const allowLeave = ref(false)
const initial = ref('')
const customFields = shallowRef<RecordField[]>([])
const fields = computed(() => [...props.definition.fields, ...customFields.value])
let controller: AbortController | undefined

interface TaxRow {
  id: string
  name: string
  rate: string
  account: string
  original: ManagerRecord
}
const taxRows = ref<TaxRow[]>([])
const multipleTaxes = computed(
  () => props.definition.taxComponents && state.taxRate === '2' && state.type === '1'
)
const creating = computed(() => !props.recordKey && !props.definition.singleton)
const busy = computed(() => saving.value || deleting.value)
const title = computed(() =>
  creating.value
    ? `Crear ${props.definition.singular}`
    : canEdit.value
      ? `Editar ${props.definition.singular}`
      : `Consultar ${props.definition.singular}`
)

function visible(field: RecordField) {
  return !field.show || field.show(state)
}
const sections = computed(() => {
  const groups = new Map<string, RecordField[]>()
  for (const field of fields.value.filter(visible)) {
    const fields = groups.get(field.section) ?? []
    fields.push(field)
    groups.set(field.section, fields)
  }
  return [...groups].map(([name, fields]) => ({ name, fields }))
})

function textValue(value: unknown, field?: RecordField): string {
  if (field?.kind === 'multiple') return JSON.stringify(Array.isArray(value) ? value : [])
  if (value == null) return field?.defaultValue ?? (field?.kind === 'switch' ? 'false' : '')
  const text = String(value)
  return field?.kind === 'date' ? text.slice(0, 10) : text
}

function taxRow(record: ManagerRecord = {}): TaxRow {
  return {
    id: crypto.randomUUID(),
    name: textValue(record.name),
    rate: textValue(record.componentRate) || '0',
    account: textValue(record.componentAccount),
    original: record
  }
}

function stateSnapshot() {
  return JSON.stringify([state, taxRows.value.map((row) => [row.name, row.rate, row.account])])
}
const dirty = computed(() => !loading.value && stateSnapshot() !== initial.value)

async function load() {
  controller?.abort()
  controller = new AbortController()
  const signal = controller.signal
  loading.value = true
  loadError.value = undefined
  saveError.value = ''
  try {
    const form = await getRecordForm(
      props.business,
      props.definition.resource,
      props.recordKey,
      props.definition.singleton,
      signal
    )
    if (signal.aborted) return
    original.value = form.record
    for (const key of Object.keys(state)) delete state[key]
    customFields.value = []
    canEdit.value = form.canEdit
    canDelete.value = form.canDelete
    for (const field of props.definition.fields) {
      state[field.key] = textValue(form.record[field.key], field)
      if (creating.value && field.kind === 'date') {
        const today = new Date()
        state[field.key] =
          `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, '0')}-${String(today.getDate()).padStart(2, '0')}`
      }
    }
    taxRows.value = Array.isArray(form.record.components) ? form.record.components.map(taxRow) : []
    if (multipleTaxes.value && !taxRows.value.length) taxRows.value.push(taxRow())

    const sources = [
      ...new Set([
        ...props.definition.fields.flatMap((field) => (field.source ? [field.source] : [])),
        ...customFieldSources(props.definition.resource)
      ])
    ]
    const results = await Promise.allSettled(
      sources.map((source) => listCatalog(props.business, source, signal))
    )
    if (signal.aborted) return
    const catalogs: Record<string, ManagerItem[]> = {}
    lookupErrors.value = []
    results.forEach((result, index) => {
      const source = sources[index]
      if (!source) return
      if (result.status === 'fulfilled') catalogs[source] = result.value.records
      else lookupErrors.value.push(source)
    })
    lookups.value = catalogs
    customFields.value = customFieldsFor(props.definition.resource, catalogs)
    for (const field of customFields.value)
      state[field.key] = textValue(recordFieldValue(form.record, field), field)
    initial.value = stateSnapshot()
  } catch (cause) {
    if (!signal.aborted) loadError.value = cause
  } finally {
    if (!signal.aborted) loading.value = false
  }
}

onMounted(load)
onBeforeUnmount(() => controller?.abort())
watch(multipleTaxes, (enabled) => {
  if (enabled && !taxRows.value.length) taxRows.value.push(taxRow())
})

onBeforeRouteLeave(() => {
  if (allowLeave.value) return true
  if (busy.value) return false
  if (dirty.value && canEdit.value)
    return window.confirm('Hay cambios sin guardar. ¿Quieres salir del formulario?')
  return true
})

function groupDescendants(field: RecordField) {
  const descendants = new Set<string>()
  if (!props.recordKey || !field.excludeDescendants) return descendants
  descendants.add(props.recordKey)
  const records = lookups.value[field.source ?? ''] ?? []
  let changed = true
  while (changed) {
    changed = false
    for (const entry of records) {
      if (descendants.has(String(entry.item.group ?? '')) && !descendants.has(entry.key)) {
        descendants.add(entry.key)
        changed = true
      }
    }
  }
  return descendants
}

const unassigned = '__unassigned__'

function optionsFor(field: RecordField, current = state[field.key]): SelectOption[] {
  const excluded = groupDescendants(field)
  const selected: string[] =
    field.kind === 'multiple' ? JSON.parse(current || '[]') : current ? [current] : []
  const options = (lookups.value[field.source ?? ''] ?? [])
    .filter(
      (entry) => !excluded.has(entry.key) && (entry.item.inactive !== true || selected.includes(entry.key))
    )
    .map((entry) => ({
      value: entry.key,
      label: `${[entry.item.code, entry.item.name || entry.item.text].filter(Boolean).join(' — ') || entry.key}${entry.item.inactive ? ' (inactivo)' : ''}`
    }))
  const result = [
    ...(field.required || field.kind === 'multiple' ? [] : [{ value: unassigned, label: 'Sin asignar' }]),
    ...(field.options ?? []),
    ...options
  ]
  for (const value of selected) {
    if (!result.some((item) => item.value === value))
      result.push({ value, label: `Valor registrado · ${value}` })
  }
  return result
}

const taxAccountField: RecordField = {
  key: 'componentAccount',
  label: 'Cuenta',
  section: '',
  kind: 'select',
  source: 'balance-sheet-account'
}

function normalizedNumber(value: string) {
  return value.trim().replace(',', '.')
}
function validNumber(value: string, integer: boolean, field: RecordField) {
  const normalized = normalizedNumber(value)
  if (!(integer ? /^-?\d+$/ : /^-?\d+(?:\.\d+)?$/).test(normalized)) return false
  const number = Number(normalized)
  if (!Number.isFinite(number)) return false
  if (integer && (!Number.isInteger(number) || number < -2147483648 || number > 2147483647)) return false
  return !(field.min != null && number < field.min) && !(field.max != null && number > field.max)
}

function validate(): FormError[] {
  const errors: FormError[] = []
  for (const field of fields.value.filter((field) => visible(field) && !field.readOnly)) {
    const value = (state[field.key] ?? '').trim()
    if (field.required && !value) errors.push({ name: field.key, message: 'Este campo es obligatorio.' })
    else if (
      value &&
      (field.kind === 'decimal' || field.kind === 'integer') &&
      !validNumber(value, field.kind === 'integer', field)
    ) {
      errors.push({ name: field.key, message: 'Introduce un número válido en el rango permitido.' })
    } else if (
      value &&
      field.kind === 'email' &&
      !/^[^\s@]+@[^\s@]+$/.test(value) &&
      value !== textValue(original.value[field.key])
    ) {
      errors.push({ name: field.key, message: 'Introduce una dirección de correo válida.' })
    } else if (value && field.kind === 'date' && !/^\d{4}-\d{2}-\d{2}$/.test(value)) {
      errors.push({ name: field.key, message: 'Introduce una fecha válida.' })
    } else if (value && groupDescendants(field).has(value)) {
      errors.push({
        name: field.key,
        message: 'Selecciona un grupo superior que no sea un descendiente del actual.'
      })
    }
  }
  if (
    props.definition.resource === 'exchange-rate' &&
    Number(normalizedNumber(state.exchangeRateValue ?? '0')) <= 0
  )
    errors.push({ name: 'exchangeRateValue', message: 'La tasa debe ser mayor que cero.' })
  if (multipleTaxes.value) {
    if (!taxRows.value.length) errors.push({ name: 'components', message: 'Añade al menos un componente.' })
    taxRows.value.forEach((row, index) => {
      if (!row.name.trim())
        errors.push({ name: `components.${index}.name`, message: 'Introduce el nombre del componente.' })
      if (!validNumber(row.rate, false, { key: '', label: '', section: '' }))
        errors.push({ name: `components.${index}.rate`, message: 'Introduce una tasa válida.' })
    })
  }
  return errors
}

function fieldValue(field: RecordField): unknown {
  const value = (state[field.key] ?? '').trim()
  if (field.kind === 'multiple') return JSON.parse(value || '[]')
  if (field.kind === 'switch') return value === 'true'
  if (!value) return null
  if (field.kind === 'decimal') return new LosslessNumber(normalizedNumber(value))
  if (field.kind === 'integer' || field.numeric) return Number(normalizedNumber(value))
  if (field.kind === 'date') return `${value}T00:00:00`
  return value
}

function buildValue(): ManagerRecord {
  const value: ManagerRecord = { ...original.value }
  for (const field of fields.value.filter((field) => visible(field) && !field.readOnly)) {
    const originalField = recordFieldValue(original.value, field)
    if ((creating.value && !field.customBucket) || state[field.key] !== textValue(originalField, field))
      assignRecordField(value, field, fieldValue(field))
  }
  if (multipleTaxes.value) {
    value.components = taxRows.value.map((row) => ({
      ...toRaw(row.original),
      name: row.name.trim(),
      componentRate: new LosslessNumber(normalizedNumber(row.rate)),
      componentAccount: row.account || null
    }))
  }
  return value
}

async function save() {
  if (!canEdit.value || busy.value) return
  saving.value = true
  saveError.value = ''
  try {
    const result = await saveRecord(props.business, props.definition.resource, buildValue(), {
      key: props.recordKey,
      singleton: props.definition.singleton,
      expectedTimestamp: creating.value ? undefined : original.value.timestamp
    })
    if (creating.value ? typeof result !== 'string' : result !== true) throw new Error('Error al guardar')
    toast.add({ title: 'Registro guardado', color: 'success', icon: 'i-lucide-circle-check' })
    initial.value = stateSnapshot()
    if (creating.value) {
      allowLeave.value = true
      await navigateTo(`${props.back}/${result}`)
    } else await load()
  } catch (cause) {
    saveError.value = managerErrorMessage(cause)
  } finally {
    saving.value = false
  }
}

async function remove() {
  if (!canDelete.value || !props.recordKey || busy.value) return
  deleting.value = true
  saveError.value = ''
  try {
    const removed = await deleteRecord(props.business, props.definition.resource, props.recordKey)
    if (!removed) throw new Error('Error al eliminar')
    toast.add({ title: 'Registro eliminado', color: 'success' })
    allowLeave.value = true
    confirmDelete.value = false
    await navigateTo(props.back)
  } catch (cause) {
    saveError.value = managerErrorMessage(cause)
    confirmDelete.value = false
  } finally {
    deleting.value = false
  }
}
</script>

<template>
  <div class="mx-auto max-w-5xl space-y-6">
    <UButton
      :to="back"
      color="neutral"
      variant="ghost"
      icon="i-lucide-arrow-left"
      label="Volver"
      class="px-0"
    />
    <div class="flex flex-wrap items-center gap-4">
      <div class="grid size-12 shrink-0 place-items-center rounded-xl bg-primary/10 text-primary">
        <UIcon :name="definition.icon" class="size-6" />
      </div>
      <div class="min-w-0 flex-1">
        <h1 class="text-2xl font-semibold tracking-tight sm:text-3xl">{{ title }}</h1>
        <p v-if="!creating && state.name" class="mt-1 text-sm text-muted">{{ state.name }}</p>
      </div>
      <UBadge v-if="!loading && !canEdit" color="neutral" variant="subtle">Solo lectura</UBadge>
    </div>
    <USkeleton v-if="loading" class="h-72 rounded-xl" />
    <RequestError v-else-if="loadError" :error="loadError" @retry="load" />
    <template v-else>
      <UAlert
        v-if="creating && !canEdit"
        color="warning"
        variant="subtle"
        title="Creación no autorizada"
        description="Tu usuario no dispone de permiso para crear registros en este catálogo."
        icon="i-lucide-lock"
      />
      <UForm :state="state" :validate="validate" class="space-y-5" @submit="save">
        <UAlert
          v-if="saveError"
          color="error"
          variant="subtle"
          title="No se pudo completar la operación"
          :description="saveError"
          icon="i-lucide-circle-alert"
        />
        <UCard v-for="section in sections" :key="section.name" :ui="{ body: 'p-5 sm:p-6' }">
          <template #header
            ><h2 class="font-semibold">{{ section.name }}</h2></template
          >
          <div class="grid gap-x-5 gap-y-5 sm:grid-cols-2">
            <UFormField
              v-for="field in section.fields"
              :key="field.key"
              :name="field.key"
              :label="field.label"
              :required="field.required"
              :description="field.hint"
              :class="field.kind === 'textarea' || field.kind === 'switch' ? 'sm:col-span-2' : ''"
            >
              <UTextarea
                v-if="field.kind === 'textarea'"
                v-model="state[field.key]"
                :disabled="!canEdit || busy || field.readOnly"
                :rows="3"
                class="w-full"
              />
              <USwitch
                v-else-if="field.kind === 'switch'"
                :model-value="state[field.key] === 'true'"
                :disabled="!canEdit || busy || field.readOnly"
                :aria-label="field.label"
                @update:model-value="(value) => (state[field.key] = value ? 'true' : 'false')"
              />
              <USelectMenu
                v-else-if="field.kind === 'multiple'"
                :model-value="JSON.parse(state[field.key] || '[]') as string[]"
                @update:model-value="(value) => (state[field.key] = JSON.stringify(value ?? []))"
                multiple
                :items="optionsFor(field)"
                value-key="value"
                :disabled="!canEdit || busy || field.readOnly"
                placeholder="Seleccionar valores"
                class="w-full"
              />
              <USelectMenu
                v-else-if="field.kind === 'select'"
                :model-value="state[field.key] || (field.required ? undefined : unassigned)"
                @update:model-value="
                  (value) => (state[field.key] = value === unassigned ? '' : (value ?? ''))
                "
                :items="optionsFor(field)"
                value-key="value"
                :search-input="Boolean(field.source)"
                :disabled="
                  !canEdit ||
                  busy ||
                  field.readOnly ||
                  (lookupErrors.includes(field.source ?? '') && !field.options?.length)
                "
                placeholder="Seleccionar"
                class="w-full"
              />
              <UInput
                v-else
                v-model="state[field.key]"
                :type="field.kind === 'date' ? 'date' : 'text'"
                :inputmode="
                  field.kind === 'decimal'
                    ? 'decimal'
                    : field.kind === 'integer'
                      ? 'numeric'
                      : field.kind === 'email'
                        ? 'email'
                        : 'text'
                "
                :placeholder="field.placeholder"
                :disabled="!canEdit || busy || field.readOnly"
                class="w-full"
              />
              <p v-if="field.source && lookupErrors.includes(field.source)" class="mt-1 text-xs text-warning">
                El catálogo asociado no está disponible para esta sesión.
              </p>
            </UFormField>
          </div>
          <div
            v-if="section.name === 'Información contable' && multipleTaxes"
            class="mt-6 space-y-4 border-t border-default pt-5"
          >
            <div class="flex flex-wrap items-center justify-between gap-2">
              <h3 class="font-medium">Componentes del impuesto</h3>
              <UButton
                v-if="canEdit"
                type="button"
                label="Añadir componente"
                icon="i-lucide-plus"
                color="neutral"
                variant="outline"
                :disabled="busy"
                @click="taxRows.push(taxRow())"
              />
            </div>
            <UFormField name="components" />
            <div
              v-for="(row, index) in taxRows"
              :key="row.id"
              class="grid items-start gap-3 rounded-lg border border-default p-3 sm:grid-cols-[1fr_100px_1fr_auto]"
            >
              <UFormField :name="`components.${index}.name`" label="Nombre" required
                ><UInput v-model="row.name" :disabled="!canEdit || busy" class="w-full"
              /></UFormField>
              <UFormField :name="`components.${index}.rate`" label="Tasa (%)" required
                ><UInput v-model="row.rate" inputmode="decimal" :disabled="!canEdit || busy" class="w-full"
              /></UFormField>
              <UFormField label="Cuenta"
                ><USelectMenu
                  :model-value="row.account || unassigned"
                  @update:model-value="(value) => (row.account = value === unassigned ? '' : (value ?? ''))"
                  :items="optionsFor(taxAccountField, row.account)"
                  value-key="value"
                  :disabled="!canEdit || busy || lookupErrors.includes('balance-sheet-account')"
                  class="w-full"
              /></UFormField>
              <UButton
                v-if="canEdit"
                type="button"
                icon="i-lucide-trash"
                color="error"
                variant="ghost"
                aria-label="Eliminar componente"
                class="mt-5"
                :disabled="busy"
                @click="taxRows.splice(index, 1)"
              />
            </div>
          </div>
        </UCard>
        <div
          class="sticky bottom-0 z-10 flex flex-wrap items-center justify-between gap-3 border-t border-default bg-default/95 px-2 py-4 backdrop-blur-sm"
        >
          <UButton
            v-if="canDelete"
            type="button"
            color="error"
            variant="outline"
            icon="i-lucide-trash"
            label="Eliminar"
            :disabled="busy"
            @click="confirmDelete = true"
          />
          <div v-else />
          <div class="flex items-center gap-2">
            <UButton
              :to="back"
              color="neutral"
              variant="outline"
              :label="canEdit ? 'Cancelar' : 'Cerrar'"
              :disabled="busy"
            /><UButton
              v-if="canEdit"
              type="submit"
              icon="i-lucide-check"
              :label="creating ? 'Crear' : 'Guardar cambios'"
              :loading="saving"
              :disabled="deleting"
            />
          </div>
        </div>
      </UForm>
      <UModal
        v-model:open="confirmDelete"
        title="Eliminar registro"
        :description="`¿Quieres eliminar el registro de ${definition.singular}? La operación se realizará en ManagerServer.`"
        :dismissible="!deleting"
      >
        <template #footer
          ><div class="flex w-full justify-end gap-2">
            <UButton
              color="neutral"
              variant="outline"
              label="Cancelar"
              :disabled="deleting"
              @click="confirmDelete = false"
            /><UButton
              color="error"
              icon="i-lucide-trash"
              label="Confirmar eliminación"
              :loading="deleting"
              @click="remove"
            /></div
        ></template>
      </UModal>
    </template>
  </div>
</template>
