<script setup lang="ts">
import { getBaseCurrency, listBusinesses, listCustomers, listSalesInvoices, listTabs, ManagerRequestError } from '~/services/manager'

definePageMeta({ key: route => route.path })
const route = useRoute()
const business = String(route.params.business)
const { data, status, error, refresh } = await useAsyncData(`overview:${business}`, async (_app, { signal }) => {
  const available = await listBusinesses(signal)
  const company = available.find(item => item.name === business)
  if (!company) throw new ManagerRequestError(403, 'Empresa no disponible')
  const tabs = await listTabs(company, signal)
  const options = { page: 1, pageSize: 5, signal }
  const [customers, invoices, currency] = await Promise.allSettled([
    tabs._links?.customers ? listCustomers(business, { ...options, pageSize: 1 }) : Promise.resolve(null),
    tabs._links?.salesInvoices ? listSalesInvoices(business, options) : Promise.resolve(null),
    getBaseCurrency(business, signal)
  ])
  return {
    customers: customers.status === 'fulfilled' ? customers.value?.total ?? null : null,
    invoices: invoices.status === 'fulfilled' ? invoices.value : null,
    currency: currency.status === 'fulfilled' ? currency.value.displayCode || currency.value.code : null
  }
}, { lazy: true, getCachedData: () => undefined })
</script>

<template>
  <div class="space-y-7">
    <div class="flex flex-wrap items-start justify-between gap-3">
      <div>
        <p class="mb-1 text-sm text-muted">Resumen de empresa</p>
        <h1 class="break-words text-2xl font-semibold tracking-tight sm:text-3xl">{{ business }}</h1>
      </div>
      <UButton color="neutral" variant="outline" icon="i-lucide-refresh-cw" label="Actualizar" :loading="status === 'pending'" @click="refresh()" />
    </div>

    <div v-if="status === 'pending'" class="grid gap-4 sm:grid-cols-3"><USkeleton v-for="i in 3" :key="i" class="h-32 rounded-xl" /></div>
    <RequestError v-else-if="error" :error="error" @retry="refresh()" />
    <template v-else-if="data">
      <div class="grid gap-4 sm:grid-cols-3">
        <UCard :ui="{ body: 'p-5' }">
          <div class="flex items-center justify-between gap-2 text-sm text-muted">Clientes <UIcon name="i-lucide-users" class="size-5 text-primary" /></div>
          <p class="mt-4 text-3xl font-semibold tracking-tight">{{ data.customers === null ? '—' : data.customers.toLocaleString('es-CO') }}</p>
          <UButton v-if="data.customers !== null" :to="businessPath(business, '/customers')" variant="link" trailing-icon="i-lucide-arrow-right" label="Ver clientes" class="mt-2 px-0" />
          <p v-else class="mt-2 text-sm text-muted">Consulta no disponible</p>
        </UCard>
        <UCard :ui="{ body: 'p-5' }">
          <div class="flex items-center justify-between gap-2 text-sm text-muted">Facturas de venta <UIcon name="i-lucide-receipt-text" class="size-5 text-primary" /></div>
          <p class="mt-4 text-3xl font-semibold tracking-tight">{{ data.invoices ? data.invoices.total.toLocaleString('es-CO') : '—' }}</p>
          <UButton v-if="data.invoices" :to="businessPath(business, '/sales-invoices')" variant="link" trailing-icon="i-lucide-arrow-right" label="Ver facturas" class="mt-2 px-0" />
          <p v-else class="mt-2 text-sm text-muted">Consulta no disponible</p>
        </UCard>
        <UCard :ui="{ body: 'p-5' }">
          <div class="flex items-center justify-between gap-2 text-sm text-muted">Moneda base <UIcon name="i-lucide-coins" class="size-5 text-primary" /></div>
          <p class="mt-4 text-3xl font-semibold tracking-tight">{{ data.currency || '—' }}</p>
          <p class="mt-2 text-sm text-muted">{{ data.currency ? 'Configuración de la empresa' : 'Sin código disponible' }}</p>
        </UCard>
      </div>

      <UCard>
        <template #header>
          <div class="flex flex-wrap items-center justify-between gap-2">
            <h2 class="font-semibold">Facturas recientes</h2>
            <UButton v-if="data.invoices" :to="businessPath(business, '/sales-invoices')" color="neutral" variant="outline" size="sm" label="Ver todas" trailing-icon="i-lucide-arrow-right" />
          </div>
        </template>
        <div v-if="data.invoices?.rows.length" class="divide-y divide-default">
          <NuxtLink v-for="invoice in data.invoices.rows" :key="invoice.key" :to="businessPath(business, `/sales-invoices/${invoice.key}`)" class="flex items-center gap-3 rounded-md px-1 py-4 first:pt-0 last:pb-0 hover:bg-elevated/60">
            <span class="grid size-10 shrink-0 place-items-center rounded-lg bg-elevated text-muted"><UIcon name="i-lucide-file-text" class="size-5" /></span>
            <span class="min-w-0 flex-1">
              <span class="block truncate text-sm font-medium">{{ invoice.reference || 'Factura' }}</span>
              <span class="block truncate text-xs text-muted">{{ invoice.customer || 'Sin cliente' }} · {{ formatDate(invoice.issueDate) }}</span>
            </span>
            <span class="text-right"><span class="block text-sm font-medium">{{ formatMoney(invoice.invoiceAmount) }}</span><UBadge :color="managerStatus(invoice.status).color" variant="subtle" size="sm">{{ managerStatus(invoice.status).label }}</UBadge></span>
          </NuxtLink>
        </div>
        <UEmpty v-else icon="i-lucide-receipt-text" :title="data.invoices ? 'No hay facturas' : 'Facturas no disponibles'" :description="data.invoices ? 'Las nuevas facturas aparecerán aquí.' : 'Comprueba los permisos de tu usuario.'" />
      </UCard>
    </template>
  </div>
</template>
