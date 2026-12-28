<script setup lang="ts">
import { partners } from '~/utils/record-definitions'
definePageMeta({ key: (route) => route.path })
const route = useRoute()
const business = String(route.params.business)
const key = String(route.params.key)
</script>
<template>
  <ManagerRecordEditor
    :business="business"
    :definition="partners.customers"
    :record-key="key"
    :back="businessPath(business, '/customers')"
  />
</template>
