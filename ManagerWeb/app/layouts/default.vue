<script setup lang="ts">
import type { DropdownMenuItem, NavigationMenuItem } from '@nuxt/ui'

const route = useRoute()
const workspace = useWorkspaceStore()
const business = computed(() => typeof route.params.business === 'string' ? route.params.business : '')
const companyItems = computed<DropdownMenuItem[]>(() => workspace.businesses.map(item => ({
  label: item.name,
  icon: item.name === business.value ? 'i-lucide-check' : 'i-lucide-building-2',
  to: businessPath(item.name)
})))
const navigation = computed<NavigationMenuItem[][]>(() => [
  [{ label: 'Empresas', icon: 'i-lucide-building-2', to: '/', exact: true }],
  ...(business.value ? [[
    { label: 'Resumen', icon: 'i-lucide-layout-dashboard', to: businessPath(business.value), exact: true },
    { label: 'Clientes', icon: 'i-lucide-users', to: businessPath(business.value, '/customers') },
    { label: 'Proveedores', icon: 'i-lucide-truck', to: businessPath(business.value, '/suppliers') },
    { label: 'Facturas de venta', icon: 'i-lucide-receipt-text', to: businessPath(business.value, '/sales-invoices') },
    { label: 'Catálogos contables', icon: 'i-lucide-list-tree', to: businessPath(business.value, '/catalogs') }
  ]] : [])
])

const section = computed(() => {
  if (route.path.includes('/customers')) return 'Clientes'
  if (route.path.includes('/suppliers')) return 'Proveedores'
  if (route.path.includes('/catalogs')) return 'Catálogos contables'
  if (route.path.includes('/sales-invoices')) return 'Facturas de venta'
  return business.value ? 'Resumen' : 'Empresas'
})

watch(() => workspace.status, status => {
  const inaccessible = status === 'ready' && business.value && !workspace.businesses.some(item => item.name === business.value)
  if (status === 'unauthenticated' || inaccessible) {
    clearNuxtData()
    if (business.value) navigateTo('/')
  }
})

async function refreshOnFocus() {
  await workspace.refresh()
  if (workspace.status === 'ready') await refreshNuxtData()
}

onMounted(() => {
  workspace.refresh()
  window.addEventListener('focus', refreshOnFocus)
})
onBeforeUnmount(() => window.removeEventListener('focus', refreshOnFocus))
</script>

<template>
  <UDashboardGroup unit="px" storage-key="manager-web-layout">
    <UDashboardSidebar
      id="manager-navigation"
      class="manager-chrome bg-elevated/35"
      :default-size="248"
      :min-size="220"
      :max-size="340"
      collapsible
      resizable
    >
      <template #header="{ collapsed }">
        <NuxtLink to="/" class="flex min-w-0 items-center gap-3 px-1 py-2" aria-label="ManagerWeb, empresas">
          <span class="grid size-9 shrink-0 place-items-center rounded-lg bg-primary text-inverted">
            <UIcon name="i-lucide-book-open-text" class="size-5" />
          </span>
          <span v-if="!collapsed" class="min-w-0">
            <span class="block text-base font-semibold leading-tight tracking-tight">ManagerWeb</span>
            <span class="block text-xs text-muted">Espacio contable</span>
          </span>
        </NuxtLink>
      </template>

      <template #default="{ collapsed }">
        <UDropdownMenu v-if="companyItems.length" :items="companyItems" :content="{ align: 'start' }">
          <UButton
            color="neutral"
            variant="outline"
            class="w-full justify-start"
            icon="i-lucide-building-2"
            :label="collapsed ? undefined : business || 'Seleccionar empresa'"
            :trailing-icon="collapsed ? undefined : 'i-lucide-chevrons-up-down'"
            aria-label="Cambiar empresa"
            :ui="{ label: 'truncate' }"
          />
        </UDropdownMenu>

        <div class="pt-2">
          <UNavigationMenu orientation="vertical" :items="navigation" :collapsed="collapsed" tooltip />
        </div>
      </template>

      <template #footer="{ collapsed }">
        <div class="flex w-full flex-col gap-2 pb-2">
          <UButton
            to="/"
            external
            target="_blank"
            color="neutral"
            variant="ghost"
            icon="i-lucide-external-link"
            :label="collapsed ? undefined : 'Manager original'"
            aria-label="Abrir Manager original"
            class="justify-start"
          />
          <div v-if="!collapsed" class="flex items-center gap-2 border-t border-default px-2 pt-3 text-xs text-muted">
            <span class="size-2 rounded-full" :class="workspace.status === 'ready' ? 'bg-success' : workspace.status === 'loading' || workspace.status === 'idle' ? 'bg-warning' : 'bg-error'" />
            {{ workspace.status === 'ready' ? 'Servidor conectado' : workspace.status === 'loading' || workspace.status === 'idle' ? 'Conectando' : 'Sesión no disponible' }}
          </div>
        </div>
      </template>
    </UDashboardSidebar>

    <UDashboardPanel id="manager-content" class="min-w-0" :ui="{ body: 'p-4 sm:p-6 lg:p-8' }">
      <template #header>
        <UDashboardNavbar class="manager-chrome" :title="section" :as="{ root: 'div', title: 'div' }" :toggle="false">
          <template #leading>
            <UDashboardSidebarToggle />
            <UDashboardSidebarCollapse class="hidden lg:flex" />
          </template>
          <template #right>
            <span v-if="business" class="hidden max-w-52 truncate text-sm text-muted sm:inline">{{ business }}</span>
            <UColorModeButton />
          </template>
        </UDashboardNavbar>
      </template>
      <template #body>
        <div class="mx-auto w-full max-w-7xl">
          <slot />
        </div>
      </template>
    </UDashboardPanel>
  </UDashboardGroup>
</template>
