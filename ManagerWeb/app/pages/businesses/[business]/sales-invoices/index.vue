<script setup lang="ts">
import type { TableColumn } from '@nuxt/ui'
import { listSalesInvoices } from '~/services/manager'
import type { SalesInvoiceRow } from '#shared/types/manager'

definePageMeta({ key: route => route.path })
const business = String(useRoute().params.business)
const { data, status, error, refresh, page, pageSize, search, term, submitSearch } = useManagerTable(`invoices:${business}`, options => listSalesInvoices(business, options))
const columns: TableColumn<SalesInvoiceRow>[] = [
  { accessorKey: 'reference', header: 'Factura' },
  { accessorKey: 'issueDate', header: 'Fecha' },
  { accessorKey: 'customer', header: 'Cliente' },
  { accessorKey: 'invoiceAmount', header: 'Importe', meta: { class: { th: 'text-right', td: 'text-right' } } },
  { accessorKey: 'balanceDue', header: 'Por cobrar', meta: { class: { th: 'text-right', td: 'text-right' } } },
  { accessorKey: 'status', header: 'Estado' },
  { id: 'actions', header: '' }
]
</script>

<template>
  <div class="space-y-6">
    <div class="flex flex-wrap items-start justify-between gap-4">
      <div>
        <h1 class="text-2xl font-semibold tracking-tight sm:text-3xl">Facturas de venta</h1>
        <p class="mt-2 text-sm text-muted">Consulta las facturas y los saldos calculados por ManagerServer.</p>
      </div>
      <UButton color="neutral" variant="outline" icon="i-lucide-refresh-cw" label="Actualizar" :loading="status === 'pending'" @click="refresh()" />
    </div>

    <UCard :ui="{ body: 'p-0 sm:p-0', footer: 'px-4 py-3 sm:px-5' }">
      <template #header>
        <form class="flex flex-wrap items-center gap-2" @submit.prevent="submitSearch">
          <UInput v-model="search" icon="i-lucide-search" placeholder="Número de factura, cliente o descripción" aria-label="Buscar facturas" class="min-w-0 flex-1 sm:max-w-md" />
          <UButton type="submit" label="Buscar" color="neutral" variant="outline" />
        </form>
      </template>

      <div v-if="error" class="p-4"><RequestError :error="error" @retry="refresh()" /></div>
      <UTable v-else :data="status === 'success' ? data?.rows ?? [] : []" :columns="columns" :loading="status === 'pending' || status === 'idle'" :ui="{ th: 'bg-elevated/50 whitespace-nowrap', td: 'whitespace-normal' }">
        <template #reference-cell="{ row }">
          <NuxtLink :to="businessPath(business, `/sales-invoices/${row.original.key}`)" class="block font-medium text-highlighted hover:text-primary">{{ row.original.reference || 'Sin referencia' }}</NuxtLink>
          <span v-if="row.original.description" class="mt-0.5 block max-w-48 truncate text-xs text-muted" :title="row.original.description">{{ row.original.description }}</span>
        </template>
        <template #issueDate-cell="{ row }"><span class="whitespace-nowrap">{{ formatDate(row.original.issueDate) }}</span></template>
        <template #customer-cell="{ row }">{{ row.original.customer || '—' }}</template>
        <template #invoiceAmount-cell="{ row }"><span class="font-medium whitespace-nowrap">{{ formatMoney(row.original.invoiceAmount) }}</span></template>
        <template #balanceDue-cell="{ row }"><span class="whitespace-nowrap">{{ formatMoney(row.original.balanceDue) }}</span></template>
        <template #status-cell="{ row }"><UBadge :color="managerStatus(row.original.status).color" variant="subtle">{{ managerStatus(row.original.status).label }}</UBadge></template>
        <template #actions-cell="{ row }"><UButton :to="businessPath(business, `/sales-invoices/${row.original.key}`)" color="neutral" variant="ghost" icon="i-lucide-chevron-right" aria-label="Ver factura" /></template>
        <template #empty><UEmpty icon="i-lucide-receipt-text" :title="term ? 'Sin coincidencias' : 'No hay facturas'" :description="term ? 'Prueba con otro término de búsqueda.' : 'Las facturas registradas en ManagerServer aparecerán aquí.'" class="py-8" /></template>
      </UTable>

      <template #footer>
        <div v-if="data && status === 'success'" class="flex flex-wrap items-center justify-between gap-3">
          <span class="text-sm text-muted">{{ data.total.toLocaleString('es-CO') }} {{ data.total === 1 ? 'factura' : 'facturas' }}{{ term ? (data.total === 1 ? ' encontrada' : ' encontradas') : '' }}</span>
          <UPagination v-model:page="page" :total="data.total" :items-per-page="pageSize" :sibling-count="1" />
        </div>
      </template>
    </UCard>
  </div>
</template>
