<script setup>
import { useRoute } from 'vue-router'
import { ROLE_LABEL } from '../stores/auth'
const route = useRoute()
</script>

<template>
  <div class="panel empty">
    <i class="pi pi-lock" style="font-size: 2rem" />
    <h2>Privilégio insuficiente</h2>
    <p>Esta área requer o perfil <b>{{ ROLE_LABEL[route.query.need] || 'superior' }}</b>. Solicite acesso a um administrador do CfgGuard.</p>
    <RouterLink to="/">Voltar à visão geral</RouterLink>
  </div>
</template>
