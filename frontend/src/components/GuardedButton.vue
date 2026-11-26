<script setup>
// Botão que respeita o perfil: sem privilégio, fica desabilitado e explica qual perfil é necessário.
import { computed } from 'vue'
import { useAuth, ROLE_LABEL } from '../stores/auth'

const props = defineProps({ role: { type: String, default: 'operator' } })
const auth = useAuth()
const allowed = computed(() => auth.can(props.role))
const tip = computed(() => (allowed.value ? null : `Requer perfil ${ROLE_LABEL[props.role]} ou superior`))
</script>

<template>
  <span v-tooltip.top="tip" class="guarded">
    <Button v-bind="$attrs" :disabled="!allowed || $attrs.disabled" />
  </span>
</template>

<style scoped>
.guarded { display: inline-flex; }
</style>
