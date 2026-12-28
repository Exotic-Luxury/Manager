<script setup lang="ts">
import type { TableColumn } from '@nuxt/ui'
import type { CustomerRow, SupplierRow } from '#shared/types/manager'
import { getCollection, listCustomers, listSuppliers } from '~/services/manager'
import { partners } from '~/utils/record-definitions'

type PartnerRow = CustomerRow | SupplierRow
const props = defineProps<{ business: string; kind: 'customers' | 'suppliers' }>()
const definition = partners[props.kind]
const customer = props.kind === 'customers'
const base = businessPath(props.business, `/${props.kind}`)
const { data, status, error, refresh, page, pageSize, search, term, submitSearch } =
  useManagerTable<PartnerRow>(`${props.kind}:${props.business}`, (options) =>
    customer ? listCustomers(props.business, options) : listSuppliers(props.business, options)
  )
const { data: permissions, refresh: refreshPermissions } = await useAsyncData(
  `partner-actions:${props.business}:${props.kind}`,
  (_app, { signal }) => getCollection(props.business, definition.resource, { pageSize: 0, signal }),
  { lazy: true, getCachedData: () => undefined }
)
const columns: TableColumn<PartnerRow>[] = [
  { accessorKey: 'name', header: customer ? 'Cliente' : 'Proveedor' },
  { accessorKey: 'emailAddress', header: 'Correo electrónico' },
  {
    id: 'balance',
    header: customer ? 'Por cobrar' : 'Por pagar',
    meta: { class: { th: 'text-right', td: 'text-right' } }
  },
  { accessorKey: 'status', header: 'Estado' },
  { id: 'actions', header: '' }
]
function balance(row: PartnerRow) {
  return 'accountsReceivable' in row ? row.accountsReceivable : row.accountsPayable
}
function reload() {
  refresh()
  refreshPermissions()
}
</script>

<template>
  <div class="space-y-6">
    <div class="flex flex-wrap items-start justify-between gap-4">
      <div>
        <h1 class="text-2xl font-semibold tracking-tight sm:text-3xl">{{ definition.label }}</h1>
        <p class="mt-2 text-sm text-muted">
          {{
            customer
              ? 'Gestiona tus clientes y sus cuentas por cobrar.'
              : 'Gestiona tus proveedores y sus cuentas por pagar.'
          }}
        </p>
      </div>
      <div class="flex flex-wrap gap-2">
        <UButton
          color="neutral"
          variant="outline"
          icon="i-lucide-refresh-cw"
          label="Actualizar"
          :loading="status === 'pending'"
          @click="reload"
        />
        <UButton
          v-if="permissions?._actions.create"
          :to="`${base}/new`"
          icon="i-lucide-plus"
          :label="customer ? 'Nuevo cliente' : 'Nuevo proveedor'"
        />
      </div>
    </div>
    <UCard :ui="{ body: 'p-0 sm:p-0', footer: 'px-4 py-3 sm:px-5' }">
      <template #header
        ><form class="flex flex-wrap items-center gap-2" @submit.prevent="submitSearch">
          <UInput
            v-model="search"
            icon="i-lucide-search"
            :placeholder="
              customer ? 'Nombre, código o dato del cliente' : 'Nombre, código o dato del proveedor'
            "
            :aria-label="`Buscar ${definition.label.toLowerCase()}`"
            class="min-w-0 flex-1 sm:max-w-md"
          /><UButton type="submit" label="Buscar" color="neutral" variant="outline" /></form
      ></template>
      <div v-if="error" class="p-4"><RequestError :error="error" @retry="reload" /></div>
      <UTable
        v-else
        :data="status === 'success' ? (data?.rows ?? []) : []"
        :columns="columns"
        :loading="status === 'pending' || status === 'idle'"
        :ui="{ th: 'bg-elevated/50 whitespace-nowrap', td: 'whitespace-normal', base: 'min-w-full' }"
      >
        <template #name-cell="{ row }"
          ><NuxtLink
            :to="`${base}/${row.original.key}`"
            class="block font-medium text-highlighted hover:text-primary"
            >{{ row.original.name || 'Sin nombre'
            }}<span v-if="row.original.code" class="mt-0.5 block text-xs font-normal text-muted">{{
              row.original.code
            }}</span></NuxtLink
          ></template
        >
        <template #emailAddress-cell="{ row }"
          ><span class="text-sm text-muted">{{ row.original.emailAddress || '—' }}</span></template
        >
        <template #balance-cell="{ row }"
          ><span class="font-medium whitespace-nowrap">{{
            formatMoney(balance(row.original))
          }}</span></template
        >
        <template #status-cell="{ row }"
          ><UBadge :color="managerStatus(row.original.status).color" variant="subtle">{{
            managerStatus(row.original.status).label
          }}</UBadge></template
        >
        <template #actions-cell="{ row }"
          ><UButton
            :to="`${base}/${row.original.key}`"
            color="neutral"
            variant="ghost"
            icon="i-lucide-chevron-right"
            :aria-label="`Ver ${definition.singular}`"
        /></template>
        <template #empty
          ><UEmpty
            :icon="definition.icon"
            :title="term ? 'Sin coincidencias' : `Sin ${definition.label.toLowerCase()}`"
            :description="
              term
                ? 'Prueba con otro término de búsqueda.'
                : 'Los registros de ManagerServer aparecerán aquí.'
            "
            class="py-8"
        /></template>
      </UTable>
      <template #footer
        ><div v-if="data && status === 'success'" class="flex flex-wrap items-center justify-between gap-3">
          <span class="text-sm text-muted"
            >{{ data.total.toLocaleString('es-CO') }}
            {{ data.total === 1 ? definition.singular : definition.label.toLowerCase()
            }}{{ term ? (data.total === 1 ? ' encontrado' : ' encontrados') : '' }}</span
          ><UPagination
            v-model:page="page"
            :total="data.total"
            :items-per-page="pageSize"
            :sibling-count="1"
          /></div
      ></template>
    </UCard>
  </div>
</template>
