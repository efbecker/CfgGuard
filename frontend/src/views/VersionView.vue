<script setup>
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { get } from '../api'
import { bytes, dt, scopeLabel } from '../format'

const route = useRoute()
const router = useRouter()
const v = ref(null)

onMounted(async () => {
  v.value = await get(`/api/versions/${route.params.id}`)
  if (route.query.diff && v.value.previous_id) {
    router.replace({ name: 'diff', query: { left: v.value.previous_id, right: v.value.id } })
  }
})
const lines = computed(() => (v.value ? v.value.content.replace(/\n$/, '').split('\n') : []))
</script>

<template>
  <div v-if="v">
    <div class="page-head">
      <div><h1>{{ v.hostname }} · {{ scopeLabel(v) }}</h1>
        <div class="sub">Capturada em {{ dt(v.captured_at) }} · {{ bytes(v.size_bytes) }} · {{ v.line_count }} linhas · SHA-256 <span class="mono">{{ v.sha256.slice(0, 16) }}…</span></div></div>
      <div class="row">
        <RouterLink :to="`/devices/${v.device_id}`"><Button label="Voltar ao ativo" icon="pi pi-arrow-left" text /></RouterLink>
        <RouterLink v-if="v.previous_id" :to="{ name: 'diff', query: { left: v.previous_id, right: v.id } }"><Button label="Diff com a anterior" icon="pi pi-arrows-h" outlined /></RouterLink>
        <a :href="`/api/versions/${v.id}/download`"><Button label="Download" icon="pi pi-download" /></a>
      </div>
    </div>
    <div class="panel code"><table><tbody><tr v-for="(l, i) in lines" :key="i"><td class="ln">{{ i + 1 }}</td><td class="tx">{{ l }}</td></tr></tbody></table></div>
  </div>
  <ProgressSpinner v-else />
</template>

<style scoped>
.code { padding: 0; overflow: auto; max-height: calc(100vh - 220px); }
table { border-collapse: collapse; font: 12.5px/1.45 ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; width: 100%; }
.ln { color: var(--cg-muted); text-align: right; padding: 0 10px; user-select: none; border-right: 1px solid var(--cg-border); width: 1%; white-space: nowrap; }
.tx { white-space: pre; padding: 0 12px; }
</style>
