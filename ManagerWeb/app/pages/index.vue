<script setup lang="ts">
const workspace = useWorkspaceStore()
const search = ref('')
const visibleBusinesses = computed(() => workspace.businesses.filter(item => item.name.toLocaleLowerCase('es').includes(search.value.trim().toLocaleLowerCase('es'))))
</script>

<template>
  <div class="space-y-7">
    <div class="flex flex-wrap items-start justify-between gap-4">
      <div>
        <h1 class="text-2xl font-semibold tracking-tight sm:text-3xl">Tus empresas</h1>
        <p class="mt-2 text-sm text-muted">Selecciona una empresa para acceder a sus registros contables.</p>
      </div>
      <UButton color="neutral" variant="outline" icon="i-lucide-refresh-cw" label="Actualizar" :loading="workspace.status === 'loading'" @click="workspace.refresh()" />
    </div>

    <div v-if="workspace.status === 'idle' || workspace.status === 'loading'" class="grid gap-4 sm:grid-cols-2 xl:grid-cols-3" aria-label="Cargando empresas">
      <USkeleton v-for="i in 3" :key="i" class="h-36 w-full rounded-xl" />
    </div>

    <UCard v-else-if="workspace.status === 'unauthenticated'" class="max-w-xl">
      <div class="space-y-4">
        <UIcon name="i-lucide-lock-keyhole" class="size-9 text-primary" />
        <h2 class="text-lg font-semibold">Inicia sesión en ManagerServer</h2>
        <p class="text-sm text-muted">Abre el inicio de sesión original en una pestaña y autentícate. Regresa aquí cuando hayas terminado para comprobar tu sesión.</p>
        <div class="flex flex-wrap gap-2">
          <UButton to="/login" external target="_blank" label="Iniciar sesión" icon="i-lucide-external-link" />
          <UButton color="neutral" variant="outline" label="Comprobar sesión" @click="workspace.refresh()" />
        </div>
      </div>
    </UCard>

    <UAlert v-else-if="workspace.status === 'error'" color="error" variant="subtle" title="No se pudo conectar con ManagerServer" :description="workspace.error" icon="i-lucide-circle-alert" />

    <template v-else>
      <div class="flex flex-wrap items-center justify-between gap-4 border-b border-default pb-4">
        <UInput v-model="search" icon="i-lucide-search" placeholder="Buscar empresa" aria-label="Buscar empresa" class="w-full sm:max-w-xs" />
        <span class="text-sm text-muted">{{ workspace.businesses.length }} {{ workspace.businesses.length === 1 ? 'empresa' : 'empresas' }}</span>
      </div>

      <div v-if="visibleBusinesses.length" class="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
        <NuxtLink v-for="item in visibleBusinesses" :key="item.name" :to="businessPath(item.name)" class="group rounded-xl focus-visible:outline-2 focus-visible:outline-primary">
          <UCard :ui="{ root: 'h-full transition-shadow group-hover:ring-primary/50 group-hover:shadow-md', body: 'p-5 sm:p-5' }">
            <div class="flex items-start justify-between gap-3">
              <div class="grid size-12 shrink-0 place-items-center rounded-lg bg-primary/10 text-primary">
                <UIcon name="i-lucide-building-2" class="size-6" />
              </div>
              <UIcon name="i-lucide-arrow-up-right" class="size-5 text-muted transition-colors group-hover:text-primary" />
            </div>
            <h2 class="mt-5 break-words text-lg font-semibold tracking-tight">{{ item.name }}</h2>
            <p class="mt-1 text-sm text-muted">Abrir espacio de trabajo</p>
          </UCard>
        </NuxtLink>
      </div>

      <UEmpty v-else-if="workspace.businesses.length" icon="i-lucide-search" title="Sin coincidencias" description="Prueba con otro nombre de empresa." />
      <UEmpty v-else icon="i-lucide-building-2" title="Todavía no hay empresas disponibles" description="Puedes crear o importar una empresa desde ManagerServer.">
        <template #actions>
          <UButton to="/" external target="_blank" icon="i-lucide-external-link" label="Abrir Manager" />
        </template>
      </UEmpty>
    </template>
  </div>
</template>
