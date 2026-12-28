<script setup lang="ts">
import { catalogs } from '~/utils/record-definitions'
definePageMeta({ key: (route) => route.path })
const route = useRoute()
const business = String(route.params.business)
const id = String(route.params.catalog)
const key = String(route.params.key)
const definition = Object.hasOwn(catalogs, id) ? catalogs[id] : undefined
if (!definition || definition.singleton)
  throw createError({ statusCode: 404, statusMessage: 'Catálogo no encontrado' })
</script>
<template>
  <ManagerRecordEditor
    v-if="definition"
    :business="business"
    :definition="definition"
    :record-key="key"
    :back="businessPath(business, `/catalogs/${id}`)"
  />
</template>
