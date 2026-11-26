<script setup>
import { ref, watch } from 'vue'
import { get } from '../api'
import { dt, duration, JOB_KIND, JOB_STATUS, scopeLabel } from '../format'

const props = defineProps({ jobId: Number })
const visible = defineModel('visible', { type: Boolean })
const job = ref(null)

watch(() => [props.jobId, visible.value], async () => {
  if (visible.value && props.jobId) job.value = await get(`/api/jobs/${props.jobId}`)
}, { immediate: true })
</script>

<template>
  <Dialog v-model:visible="visible" :header="`Execução #${jobId}`" modal :style="{ width: '760px', maxWidth: '96vw' }">
    <div v-if="job" class="form">
      <dl class="kv">
        <dt>Tipo</dt><dd>{{ JOB_KIND[job.kind] || job.kind }}<span v-if="job.hostname"> · {{ job.hostname }}</span></dd>
        <dt>Status</dt><dd><Tag :severity="JOB_STATUS[job.status]?.severity" :value="JOB_STATUS[job.status]?.label || job.status" /></dd>
        <dt>Disparo</dt><dd>{{ job.trigger === 'manual' ? `Manual por ${job.requested_by_name || '—'}` : job.trigger === 'schedule' ? 'Agendado' : 'Sistema' }}</dd>
        <dt>Na fila em</dt><dd>{{ dt(job.queued_at) }}</dd>
        <dt>Início / fim</dt><dd>{{ dt(job.started_at) }} → {{ dt(job.finished_at) }} ({{ duration(job.duration_ms) }})</dd>
        <dt>Tentativas</dt><dd>{{ job.attempt }} de {{ job.max_attempts }}</dd>
        <dt v-if="job.error_message">Erro</dt><dd v-if="job.error_message" class="err-text">{{ job.error_message }}</dd>
      </dl>
      <DataTable v-if="job.targets?.length" :value="job.targets" size="small">
        <Column header="Alvo"><template #body="{ data }">{{ scopeLabel(data) }}</template></Column>
        <Column header="Resultado"><template #body="{ data }"><Tag :severity="JOB_STATUS[data.status]?.severity" :value="data.changed ? 'Nova versão' : JOB_STATUS[data.status]?.label" /></template></Column>
        <Column header=""><template #body="{ data }"><RouterLink v-if="data.version_id" :to="`/versions/${data.version_id}${data.changed ? '?diff=1' : ''}`">ver</RouterLink>
          <span v-else class="err-text small">{{ data.error_message }}</span></template></Column>
      </DataTable>
      <div v-if="job.log"><label class="muted small">Log</label><pre class="log">{{ job.log }}</pre></div>
    </div>
    <ProgressSpinner v-else />
  </Dialog>
</template>

<style scoped>
.log { background: #05080f; color: #cbd5e1; padding: 10px; border-radius: 8px; max-height: 260px; overflow: auto; font-size: 12px; white-space: pre-wrap; }
</style>
