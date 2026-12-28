<script setup lang="ts">
import type { TableColumn } from '@nuxt/ui'
import type { ManagerItem } from '#shared/types/manager'
import type { RecordDefinition } from '~/utils/record-definitions'
import { listCatalog } from '~/services/manager'

const props = defineProps<{ business: string; definition: RecordDefinition }>()
const base = businessPath(props.business, `/catalogs/${props.definition.resource}`)
const { data, error, status, refresh } = await useAsyncData(
  `catalog:${props.business}:${props.definition.resource}`,
  async (_app, { signal }) => {
    const result = await listCatalog(props.business, props.definition.resource, signal)
    const currencies =
      props.definition.resource === 'exchange-rate'
        ? await listCatalog(props.business, 'foreign-currency', signal).catch(() => null)
        : null
    return { ...result, currencies: currencies?.records ?? [] }
  },
  { lazy: true, getCachedData: () => undefined }
)
const search = ref('')
const page = ref(1)
const pageSize = 25

function name(entry: ManagerItem) {
  if (props.definition.resource === 'exchange-rate') {
    const currency = data.value?.currencies.find((item) => item.key === entry.item.currency)
    return [
      currency?.item.code ?? currency?.item.name ?? 'Moneda',
      formatDate(String(entry.item.date ?? ''))
    ].join(' · ')
  }
  return String(entry.item.name || entry.item.code || 'Sin nombre')
}
function detail(entry: ManagerItem) {
  const item = entry.item
  if (props.definition.resource === 'tax-code') {
    if (String(item.taxRate) === '0') return 'Tasa cero'
    if (String(item.taxRate) === '1') return 'Importe completo'
    return String(item.type) === '1' ? 'Tasas múltiples' : `${item.rate ?? 0} %`
  }
  if (props.definition.resource === 'exchange-rate')
    return `${item.exchangeRateValue ?? '—'}${item.exchangeRateIsInverse ? ' · Inversa' : ''}`
  if (props.definition.resource === 'foreign-currency') return `${item.decimalPlaces ?? 2} decimales`
  if (props.definition.resource.endsWith('-group')) return `Posición ${item.position ?? 0}`
  return item.position != null ? `Posición ${item.position}` : '—'
}
const columns: TableColumn<ManagerItem>[] = [
  { id: 'name', header: props.definition.resource === 'exchange-rate' ? 'Fecha y moneda' : 'Nombre' },
  {
    id: 'detail',
    header:
      props.definition.resource === 'tax-code' || props.definition.resource === 'exchange-rate'
        ? 'Tasa'
        : 'Información'
  },
  ...(props.definition.fields.some((field) => field.key === 'inactive')
    ? [{ id: 'status', header: 'Estado' }]
    : []),
  { id: 'actions', header: '' }
]
const filtered = computed(() =>
  (data.value?.records ?? []).filter((entry) =>
    `${name(entry)} ${entry.item.code ?? ''} ${detail(entry)}`
      .toLocaleLowerCase('es')
      .includes(search.value.trim().toLocaleLowerCase('es'))
  )
)
const rows = computed(() => filtered.value.slice((page.value - 1) * pageSize, page.value * pageSize))
watch(search, () => (page.value = 1))
watch(filtered, (items) => {
  if (page.value > Math.max(1, Math.ceil(items.length / pageSize))) page.value = 1
})
</script>

<template>
  <div class="space-y-6">
    <UButton
      :to="businessPath(business, '/catalogs')"
      icon="i-lucide-arrow-left"
      label="Volver a catálogos"
      color="neutral"
      variant="ghost"
      class="px-0"
    />
    <div class="flex flex-wrap items-start justify-between gap-4">
      <div>
        <h1 class="text-2xl font-semibold tracking-tight sm:text-3xl">{{ definition.label }}</h1>
        <p class="mt-2 text-sm text-muted">{{ definition.summary }}</p>
      </div>
      <div class="flex gap-2">
        <UButton
          color="neutral"
          variant="outline"
          icon="i-lucide-refresh-cw"
          label="Actualizar"
          :loading="status === 'pending'"
          @click="refresh()"
        /><UButton
          v-if="data?.actions.create"
          :to="`${base}/new`"
          icon="i-lucide-plus"
          label="Crear registro"
        />
      </div>
    </div>
    <RequestError v-if="error" :error="error" @retry="refresh()" />
    <UCard v-else :ui="{ body: 'p-0 sm:p-0' }">
      <template #header
        ><UInput
          v-model="search"
          icon="i-lucide-search"
          placeholder="Buscar en el catálogo"
          aria-label="Buscar en el catálogo"
          class="w-full sm:max-w-md"
      /></template>
      <UTable
        :data="status === 'success' ? rows : []"
        :columns="columns"
        :loading="status === 'pending' || status === 'idle'"
        :ui="{ th: 'bg-elevated/50', td: 'whitespace-normal' }"
      >
        <template #name-cell="{ row }"
          ><NuxtLink
            :to="`${base}/${row.original.key}`"
            class="font-medium text-highlighted hover:text-primary"
            >{{ name(row.original) }}</NuxtLink
          ><span v-if="row.original.item.code" class="block text-xs text-muted">{{
            row.original.item.code
          }}</span></template
        >
        <template #detail-cell="{ row }">{{ detail(row.original) }}</template>
        <template #status-cell="{ row }"
          ><UBadge :color="row.original.item.inactive ? 'neutral' : 'success'" variant="subtle">{{
            row.original.item.inactive ? 'Inactivo' : 'Activo'
          }}</UBadge></template
        >
        <template #actions-cell="{ row }"
          ><UButton
            :to="`${base}/${row.original.key}`"
            color="neutral"
            variant="ghost"
            :icon="row.original._actions.edit ? 'i-lucide-pencil' : 'i-lucide-chevron-right'"
            :aria-label="row.original._actions.edit ? 'Editar registro' : 'Consultar registro'"
        /></template>
        <template #empty
          ><UEmpty
            :icon="definition.icon"
            :title="search ? 'Sin coincidencias' : 'No hay registros'"
            :description="
              search ? 'Prueba con otra búsqueda.' : 'Los registros de este catálogo aparecerán aquí.'
            "
        /></template>
      </UTable>
      <template #footer
        ><div class="flex flex-wrap items-center justify-between gap-3">
          <span class="text-sm text-muted"
            >{{ filtered.length.toLocaleString('es-CO') }}
            {{ filtered.length === 1 ? 'registro' : 'registros' }}</span
          ><UPagination v-model:page="page" :items-per-page="pageSize" :total="filtered.length" /></div
      ></template>
    </UCard>
  </div>
</template>
