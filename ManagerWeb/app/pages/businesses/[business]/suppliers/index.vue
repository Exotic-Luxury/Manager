<script setup lang="ts">
definePageMeta({ key: (route) => route.path })
const business = String(useRoute().params.business)
</script>
<template><ManagerPartnerList :business="business" kind="suppliers" /></template>
