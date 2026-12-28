<script setup lang="ts">
import { managerErrorMessage } from '~/services/manager'

defineProps<{ error: unknown }>()
defineEmits<{ retry: [] }>()
</script>

<template>
  <UAlert color="error" variant="subtle" icon="i-lucide-circle-alert" title="No se pudieron cargar los datos" :description="managerErrorMessage(error)">
    <template #actions>
      <UButton color="neutral" variant="outline" size="sm" label="Reintentar" icon="i-lucide-refresh-cw" @click="$emit('retry')" />
      <UButton color="neutral" variant="link" size="sm" label="Volver a empresas" to="/" />
    </template>
  </UAlert>
</template>
