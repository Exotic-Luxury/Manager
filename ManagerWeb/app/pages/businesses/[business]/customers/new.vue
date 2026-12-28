<script setup lang="ts">
import { partners } from '~/utils/record-definitions'
definePageMeta({ key: (route) => route.path })
const route = useRoute()
const business = String(route.params.business)
</script>
<template>
  <ManagerRecordEditor
    :business="business"
    :definition="partners.customers"
    :back="businessPath(business, '/customers')"
  />
</template>
