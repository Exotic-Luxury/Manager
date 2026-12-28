<script setup lang="ts">
import { catalogs } from '~/utils/record-definitions'
definePageMeta({ key: (route) => route.path })
const route = useRoute()
const business = String(route.params.business)
const id = String(route.params.catalog)
const definition = Object.hasOwn(catalogs, id) ? catalogs[id] : undefined
if (!definition) throw createError({ statusCode: 404, statusMessage: 'Catálogo no encontrado' })
</script>
<template>
  <ManagerRecordEditor
    v-if="definition?.singleton"
    :business="business"
    :definition="definition"
    :back="businessPath(business, '/catalogs')"
  />
  <ManagerCatalogList v-else-if="definition" :business="business" :definition="definition" />
</template>
