<script setup>
import { useToast } from 'primevue/usetoast'
import { setToast } from './api'

setToast(useToast())
</script>

<template>
  <Toast position="top-right" />
  <ConfirmDialog />
  <RouterView />
</template>
