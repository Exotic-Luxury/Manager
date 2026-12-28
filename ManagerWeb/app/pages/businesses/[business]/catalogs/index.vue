<script setup lang="ts">
import { catalogs } from '~/utils/record-definitions'
definePageMeta({ key: (route) => route.path })
const business = String(useRoute().params.business)
const groups = [
  { title: 'Impuestos y monedas', keys: ['tax-code', 'base-currency', 'foreign-currency', 'exchange-rate'] },
  {
    title: 'Plan contable',
    keys: [
      'balance-sheet-account',
      'profit-and-loss-statement-account',
      'balance-sheet-group',
      'profit-and-loss-statement-group'
    ]
  },
  {
    title: 'Organización y control',
    keys: ['division', 'control-account-for-customers', 'control-account-for-suppliers']
  }
]
</script>

<template>
  <div class="space-y-8">
    <div>
      <h1 class="text-2xl font-semibold tracking-tight sm:text-3xl">Catálogos contables</h1>
      <p class="mt-2 text-sm text-muted">
        Configura los impuestos, las monedas y las cuentas de {{ business }}.
      </p>
    </div>
    <section v-for="group in groups" :key="group.title" class="space-y-3">
      <h2 class="text-sm font-semibold text-muted">{{ group.title }}</h2>
      <div class="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
        <NuxtLink
          v-for="resource in group.keys"
          :key="resource"
          :to="businessPath(business, `/catalogs/${resource}`)"
          class="group rounded-xl focus-visible:outline-2 focus-visible:outline-primary"
        >
          <UCard :ui="{ root: 'h-full transition-colors group-hover:ring-primary/50', body: 'p-4 sm:p-4' }">
            <div v-if="catalogs[resource]" class="flex items-start gap-3">
              <div class="grid size-10 shrink-0 place-items-center rounded-lg bg-primary/10 text-primary">
                <UIcon :name="catalogs[resource].icon" class="size-5" />
              </div>
              <div class="min-w-0 flex-1">
                <h3 class="font-medium">{{ catalogs[resource].label }}</h3>
                <p class="mt-1 text-xs leading-relaxed text-muted">{{ catalogs[resource].summary }}</p>
              </div>
              <UIcon name="i-lucide-chevron-right" class="mt-1 size-4 shrink-0 text-muted" />
            </div>
          </UCard>
        </NuxtLink>
      </div>
    </section>
  </div>
</template>
