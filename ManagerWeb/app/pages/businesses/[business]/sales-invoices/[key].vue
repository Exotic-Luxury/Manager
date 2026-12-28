<script setup lang="ts">
import { getInvoice } from '~/services/manager'

definePageMeta({ key: route => route.path })
const route = useRoute()
const business = String(route.params.business)
const key = String(route.params.key)
const { data: invoice, status, error, refresh } = await useAsyncData(`invoice:${business}:${key}`, (_app, { signal }) => getInvoice(business, key, signal), { lazy: true, getCachedData: () => undefined })

function alignment(value: string | null | undefined) {
  if (value === 'center') return 'text-center'
  if (value === 'right' || value === 'end') return 'text-end'
  return 'text-start'
}

function localImage(url: string | null | undefined) {
  return url?.startsWith('/') && !url.startsWith('//') && !url.startsWith('/\\') ? url : undefined
}
</script>

<template>
  <div class="space-y-6">
    <UButton :to="businessPath(business, '/sales-invoices')" color="neutral" variant="ghost" icon="i-lucide-arrow-left" label="Volver a facturas" class="px-0" />
    <USkeleton v-if="status === 'pending'" class="h-80 rounded-xl" />
    <RequestError v-else-if="error" :error="error" @retry="refresh()" />
    <UEmpty v-else-if="!invoice?.key || !invoice.title" title="Factura no disponible" icon="i-lucide-file-text" description="El documento puede haber sido eliminado." />
    <template v-else>
      <div class="flex flex-wrap items-center justify-between gap-3">
        <div><p class="text-sm text-muted">Documento de venta</p><h1 class="mt-1 text-2xl font-semibold tracking-tight">{{ invoice.reference || invoice.title }}</h1></div>
        <UBadge v-if="invoice.emphasis?.text" :color="invoice.emphasis.positive ? 'success' : invoice.emphasis.negative ? 'error' : 'neutral'" variant="subtle">{{ invoice.emphasis.text }}</UBadge>
      </div>
      <UCard class="manager-document max-w-5xl" :ui="{ body: 'p-5 sm:p-9' }">
        <article :dir="invoice.direction === 'rtl' ? 'rtl' : 'ltr'" class="space-y-8">
          <div class="flex flex-wrap items-start justify-between gap-6 border-b border-default pb-6">
            <div>
              <img v-if="localImage(invoice.business?.logo)" :src="localImage(invoice.business?.logo)" alt="Logo de empresa" class="mb-4 max-h-16 max-w-36 object-contain" />
              <p class="font-semibold">{{ invoice.business?.name || business }}</p>
              <p v-if="invoice.business?.address" class="mt-2 whitespace-pre-line text-sm text-muted">{{ invoice.business.address }}</p>
            </div>
            <div class="min-w-40 sm:text-end">
              <h2 class="text-3xl font-semibold tracking-tight">{{ invoice.title }}</h2>
              <p v-if="invoice.reference" class="mt-2 text-sm text-muted">{{ invoice.reference }}</p>
            </div>
          </div>

          <div class="grid gap-6 sm:grid-cols-2">
            <div>
              <p class="mb-2 text-sm font-medium text-muted">Cliente</p>
              <p class="font-semibold">{{ invoice.recipient?.name || '—' }}</p>
              <p v-if="invoice.recipient?.code" class="text-sm text-muted">{{ invoice.recipient.code }}</p>
              <p v-if="invoice.recipient?.address" class="mt-2 whitespace-pre-line text-sm text-muted">{{ invoice.recipient.address }}</p>
              <p v-if="invoice.recipient?.email" class="mt-1 break-words text-sm text-muted">{{ invoice.recipient.email }}</p>
            </div>
            <dl class="space-y-2">
              <div v-for="(field, i) in invoice.fields ?? []" :key="`${field.key}-${i}`" class="flex flex-wrap items-baseline justify-between gap-2 text-sm">
                <dt class="text-muted">{{ field.label }}</dt><dd class="font-medium">{{ field.text || '—' }}</dd>
              </div>
            </dl>
          </div>

          <p v-if="invoice.description" class="whitespace-pre-line text-sm">{{ invoice.description }}</p>

          <div v-if="invoice.table?.columns?.length" class="overflow-x-auto rounded-lg border border-default">
            <table class="w-full min-w-md text-sm">
              <thead class="border-b border-default bg-elevated/60">
                <tr><th v-for="(column, i) in invoice.table.columns" :key="i" class="px-4 py-3 font-medium" :class="alignment(column.align)">{{ column.label }}</th></tr>
              </thead>
              <tbody class="divide-y divide-default">
                <tr v-for="(row, i) in invoice.table.rows ?? []" :key="i">
                  <td v-for="(cell, j) in row.cells ?? []" :key="j" class="px-4 py-4 align-top" :class="alignment(invoice.table.columns[j]?.align)">
                    <img v-if="localImage(cell.image?.url)" :src="localImage(cell.image?.url)" alt="" class="max-h-20 max-w-32 object-contain" />
                    <span v-else class="whitespace-pre-line">{{ cell.text ?? '' }}</span>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>

          <dl v-if="invoice.table?.totals?.length" class="ml-auto max-w-md space-y-2">
            <div v-for="(total, i) in invoice.table.totals" :key="`${total.key}-${i}`" class="flex justify-between gap-4 py-2" :class="total.emphasis ? 'border-t border-default pt-3 text-lg font-semibold' : 'text-sm'">
              <dt>{{ total.label }}</dt><dd class="whitespace-nowrap text-end">{{ total.text?.trim() }}</dd>
            </div>
          </dl>

          <dl v-if="invoice.custom_fields?.length" class="space-y-2 border-t border-default pt-4">
            <div v-for="(field, i) in invoice.custom_fields" :key="`${field.key}-${i}`" class="flex flex-wrap justify-between gap-3 text-sm"><dt class="text-muted">{{ field.label }}</dt><dd>{{ field.text }}</dd></div>
          </dl>
          <UAlert v-if="invoice.footers?.length || invoice.custom_theme" color="neutral" variant="subtle" icon="i-lucide-info" title="Documento con contenido personalizado" description="El documento completo y su diseño de impresión están disponibles en Manager original." />
        </article>
      </UCard>
    </template>
  </div>
</template>
