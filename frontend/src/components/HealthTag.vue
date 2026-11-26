<script setup>
import { computed } from 'vue'
import { HEALTH } from '../format'

const props = defineProps({ value: String })
const h = computed(() => HEALTH[props.value] || HEALTH.unknown)
</script>

<template>
  <Tag :severity="h.severity" :value="h.label" :icon="h.icon" />
</template>
