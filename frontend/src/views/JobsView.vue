<script setup>
import { ref, watch } from 'vue'
import { get, post } from '../api'
import { dt, duration, JOB_KIND, JOB_STATUS } from '../format'
import { useLive } from '../live'
import JobDialog from '../components/JobDialog.vue'

const rows = ref([])
const status = ref(null)
const kind = ref(null)
const jobDialog = ref(false)
const jobId = ref(null)
const statusOpts = [{ v: null, l: 'Todos os status' }, ...Object.entries(JOB_STATUS).map(([v, s]) => ({ v, l: s.label }))]
const kindOpts = [{ v: null, l: 'Todos os tipos' }, ...Object.entries(JOB_KIND).map(([v, l]) => ({ v, l }))]

async function load() {
  const p = new URLSearchParams({ limit: 500 })
  if (status.value) p.set('status', status.value)
  if (kind.value) p.set('kind', kind.value)
  rows.value = await get('/api/jobs?' + p)
}
watch([status, kind], load)
useLive(load, { debounceMs: 1500, intervalS: 30 })
async function cancel(j) { await post(`/api/jobs/${j.id}/cancel`); load() }
function open(j) { jobId.value = j.id; jobDialog.value = true }
</script>

<template>
  <div>
    <div class="page-head"><div><h1>Execuções</h1><div class="sub">Fila e histórico de jobs (atualização em tempo real)</div></div>
      <div class="row"><Select v-model="kind" :options="kindOpts" optionLabel="l" optionValue="v" placeholder="Todos os tipos" /><Select v-model="status" :options="statusOpts" optionLabel="l" optionValue="v" placeholder="Todos os status" /></div></div>
    <div class="panel">
      <DataTable :value="rows" size="small" paginator :rows="50" rowHover @row-click="(e) => open(e.data)" style="cursor: pointer">
        <Column field="id" header="#" style="width: 70px" />
        <Column header="Tipo"><template #body="{ data }">{{ JOB_KIND[data.kind] || data.kind }}</template></Column>
        <Column header="Ativo"><template #body="{ data }"><RouterLink v-if="data.device_id" :to="`/devices/${data.device_id}`" @click.stop>{{ data.hostname }}</RouterLink>
          <span v-if="data.customer_code" class="muted small"> · {{ data.customer_code }}</span></template></Column>
        <Column header="Status"><template #body="{ data }"><Tag :severity="JOB_STATUS[data.status]?.severity" :value="JOB_STATUS[data.status]?.label || data.status" /></template></Column>
        <Column header="Disparo"><template #body="{ data }">{{ data.trigger === 'manual' ? `manual · ${data.requested_by || ''}` : data.trigger === 'schedule' ? 'agendado' : 'sistema' }}</template></Column>
        <Column header="Na fila / início"><template #body="{ data }"><span class="small">{{ dt(data.started_at || data.queued_at) }}</span></template></Column>
        <Column header="Duração"><template #body="{ data }">{{ duration(data.duration_ms) }}</template></Column>
        <Column header="Erro"><template #body="{ data }"><span class="small err-text">{{ data.error_message }}</span></template></Column>
        <Column style="width: 60px"><template #body="{ data }">
          <GuardedButton v-if="data.status === 'queued'" role="operator" icon="pi pi-times" text size="small" severity="danger" @click.stop="cancel(data)" /></template></Column>
      </DataTable>
    </div>
    <JobDialog v-model:visible="jobDialog" :jobId="jobId" />
  </div>
</template>
