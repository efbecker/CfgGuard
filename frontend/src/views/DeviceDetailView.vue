<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useToast } from 'primevue/usetoast'
import { useConfirm } from 'primevue/useconfirm'
import { del, get, patch, post } from '../api'
import { useAuth } from '../stores/auth'
import { ago, bytes, dt, duration, JOB_STATUS, scopeLabel } from '../format'
import { useLive } from '../live'
import DeviceForm from '../components/DeviceForm.vue'
import JobDialog from '../components/JobDialog.vue'

const route = useRoute()
const router = useRouter()
const toast = useToast()
const confirm = useConfirm()
const auth = useAuth()
const id = computed(() => Number(route.params.id))
const d = ref(null)
const customers = ref([])
const policies = ref([])
const targetId = ref(null)
const versions = ref([])
const selectedVersions = ref([])
const jobs = ref([])
const editing = ref(false)
const testing = ref(false)
const testResult = ref(null)
const jobDialog = ref(false)
const jobId = ref(null)

async function load() {
  d.value = await get(`/api/devices/${id.value}`)
  if (!targetId.value || !d.value.targets.find((t) => t.id === targetId.value)) targetId.value = d.value.targets[0]?.id
  jobs.value = await get(`/api/jobs?device_id=${id.value}&limit=25`)
  if (targetId.value) loadVersions()
}
async function loadVersions() {
  versions.value = await get(`/api/targets/${targetId.value}/versions`)
  selectedVersions.value = []
}
onMounted(async () => {
  ;[customers.value, policies.value] = await Promise.all([get('/api/customers'), get('/api/admin/retention-policies')])
})
watch(id, load)
watch(targetId, (v) => v && loadVersions())
useLive(load, { debounceMs: 1200, intervalS: 60 })

const target = computed(() => d.value?.targets.find((t) => t.id === targetId.value))
const custOpts = computed(() => [{ id: null, name: '— cliente do equipamento —' }, ...customers.value])
const polOpts = computed(() => [{ id: null, name: '— herda do ativo —' }, ...policies.value])

async function backupNow() {
  const r = await post(`/api/devices/${id.value}/backup`)
  toast.add({ severity: 'info', summary: 'Backup enfileirado', detail: `Execução #${r.job_id}`, life: 3000 })
  setTimeout(load, 800)
}
async function test() {
  testing.value = true
  testResult.value = null
  try { testResult.value = await post(`/api/devices/${id.value}/test`) } finally { testing.value = false }
}
async function setTarget(t, field, value) {
  await patch(`/api/targets/${t.id}`, { [field]: value })
  toast.add({ severity: 'success', summary: 'Alvo atualizado', life: 2000 })
  load()
}
function removeDevice() {
  confirm.require({
    header: 'Excluir ativo', message: `Excluir ${d.value.hostname} e TODO o histórico de configurações?`, icon: 'pi pi-trash',
    acceptProps: { label: 'Excluir', severity: 'danger' }, rejectProps: { label: 'Cancelar', text: true },
    accept: async () => { await del(`/api/devices/${id.value}`); router.push('/devices') },
  })
}
async function removeTarget(t) {
  await del(`/api/targets/${t.id}`)
  load()
}
async function togglePin(v) {
  await patch(`/api/versions/${v.id}`, { is_pinned: !v.is_pinned })
  loadVersions()
}
function compare() {
  const [a, b] = [...selectedVersions.value].sort((x, y) => new Date(x.captured_at) - new Date(y.captured_at))
  router.push({ name: 'diff', query: { left: a.id, right: b.id } })
}
function diffPrev(v, i) {
  const prev = versions.value[i + 1]
  if (prev) router.push({ name: 'diff', query: { left: prev.id, right: v.id } })
}
function openJob(j) { jobId.value = j.id; jobDialog.value = true }
function saved() { editing.value = false; load() }
</script>

<template>
  <div v-if="d">
    <div class="page-head">
      <div>
        <div class="row"><h1>{{ d.hostname }}</h1><HealthTag :value="d.health" /><Tag v-if="!d.enabled" severity="contrast" value="Backup desativado" /></div>
        <div class="sub">{{ d.customer_name }} · {{ d.device_type }} · {{ d.vendor }} {{ d.platform_name }} {{ d.os_version ? '· ' + d.os_version : '' }}</div>
      </div>
      <div class="row">
        <GuardedButton role="operator" label="Testar conexão" icon="pi pi-bolt" outlined :loading="testing" @click="test" />
        <GuardedButton role="operator" label="Backup agora" icon="pi pi-play" @click="backupNow" />
        <GuardedButton role="operator" icon="pi pi-pencil" text v-tooltip.bottom="'Editar'" @click="editing = true" aria-label="Editar" />
        <GuardedButton role="admin" icon="pi pi-trash" text severity="danger" v-tooltip.bottom="'Excluir'" @click="removeDevice" aria-label="Excluir" />
      </div>
    </div>
    <Message v-if="testResult" :severity="testResult.ok ? 'success' : 'error'" @close="testResult = null">{{ testResult.message }}
      <ul v-if="testResult.details?.steps?.length" class="small steps"><li v-for="(st, i) in testResult.details.steps" :key="i"><i class="pi pi-check" /> {{ st }}</li></ul></Message>

    <div class="grid c3">
      <div class="panel">
        <h2>Dados do ativo</h2>
        <dl class="kv">
          <dt>Endereço</dt><dd class="mono">{{ d.mgmt_address }}{{ d.port ? ':' + d.port : '' }}</dd>
          <dt>Coleta</dt><dd>{{ d.collection_method === 'api' ? 'API REST' : 'SSH' }}</dd>
          <dt>Nº de série</dt><dd>{{ d.serial_number || '—' }}</dd>
          <dt>Site</dt><dd>{{ d.site || '—' }}</dd>
          <dt>Criticidade</dt><dd>{{ d.criticality }}</dd>
          <dt>Tags</dt><dd><Tag v-for="t in d.tags" :key="t" :value="t" severity="secondary" style="margin-right: 4px" /><span v-if="!d.tags?.length">—</span></dd>
          <dt>Último OK</dt><dd>{{ ago(d.last_success_at) }}</dd>
        </dl>
        <p v-if="d.notes" class="small muted">{{ d.notes }}</p>
      </div>
      <div class="panel" style="grid-column: span 2">
        <h2>Alvos de backup <span class="muted small" v-if="d.targets.some((t) => t.scope === 'vdom')">· cada VDOM pode pertencer a um cliente diferente</span></h2>
        <DataTable :value="d.targets" size="small" :selection="target" selectionMode="single" dataKey="id"
          @row-select="(e) => (targetId = e.data.id)" :metaKeySelection="false">
          <Column header="Alvo"><template #body="{ data }"><b>{{ scopeLabel(data) }}</b>
            <Tag v-if="data.missing_since" severity="warn" value="não existe mais" style="margin-left: 6px" /></template></Column>
          <Column header="Status"><template #body="{ data }"><HealthTag :value="data.effective_health" /></template></Column>
          <Column header="Cliente"><template #body="{ data }">
            <Select v-if="data.scope === 'vdom' && auth.can('operator')" :modelValue="data.customer_id" :options="custOpts" optionLabel="name" optionValue="id"
              filter size="small" placeholder="— cliente do equipamento —" @update:modelValue="(v) => setTarget(data, 'customer_id', v)" @click.stop style="min-width: 190px" />
            <span v-else>{{ data.customer_name || d.customer_name }}</span>
            <Tag v-if="data.scope === 'vdom' && !data.customer_id" severity="warn" value="vincular" style="margin-left: 4px" /></template></Column>
          <Column header="Versões" field="version_count" />
          <Column header="Último OK"><template #body="{ data }"><span v-tooltip="data.last_error">{{ ago(data.last_success_at) }}</span></template></Column>
          <Column header="Retenção"><template #body="{ data }">
            <Select v-if="auth.can('operator')" :modelValue="data.retention_policy_id" :options="polOpts" optionLabel="name" optionValue="id" size="small" placeholder="— herda do ativo —"
              @update:modelValue="(v) => setTarget(data, 'retention_policy_id', v)" @click.stop style="min-width: 160px" />
            <span v-else class="small">{{ policies.find((p) => p.id === data.retention_policy_id)?.name || 'herda' }}</span></template></Column>
          <Column header="" style="width: 90px"><template #body="{ data }">
            <ToggleSwitch :modelValue="data.enabled" :disabled="!auth.can('operator')" @update:modelValue="(v) => setTarget(data, 'enabled', v)" @click.stop v-tooltip="data.enabled ? 'Desativar backup deste alvo' : 'Ativar'" />
            <Button v-if="data.missing_since && auth.can('operator')" icon="pi pi-trash" text severity="danger" size="small" @click.stop="removeTarget(data)" /></template></Column>
        </DataTable>
      </div>
    </div>

    <div class="panel" v-if="target">
      <div class="row between" style="margin-bottom: 10px">
        <h2 style="margin: 0">Histórico de versões — {{ scopeLabel(target) }}</h2>
        <Button label="Comparar selecionadas" icon="pi pi-arrows-h" :disabled="selectedVersions.length !== 2" @click="compare" outlined size="small" />
      </div>
      <DataTable :value="versions" v-model:selection="selectedVersions" dataKey="id" size="small" paginator :rows="20">
        <template #empty><div class="empty">Ainda não há versões. Clique em "Backup agora".</div></template>
        <Column selectionMode="multiple" style="width: 3rem" />
        <Column header="Capturada em"><template #body="{ data }"><RouterLink :to="`/versions/${data.id}`">{{ dt(data.captured_at) }}</RouterLink>
          <i v-if="data.is_pinned" class="pi pi-bookmark-fill" style="color: var(--p-primary-color); margin-left: 6px" v-tooltip="'Fixada (não expurga)'" /></template></Column>
        <Column header="Confirmada até"><template #body="{ data }"><span class="small muted">{{ ago(data.last_seen_at) }}</span></template></Column>
        <Column header="Alterações"><template #body="{ data }"><span style="color: var(--cg-ok)">+{{ data.lines_added ?? 0 }}</span> <span style="color: var(--cg-failed)">−{{ data.lines_removed ?? 0 }}</span></template></Column>
        <Column header="Tamanho"><template #body="{ data }">{{ bytes(data.size_bytes) }} · {{ data.line_count }} linhas</template></Column>
        <Column header="SHA-256"><template #body="{ data }"><span class="mono small muted">{{ data.sha256.slice(0, 12) }}</span></template></Column>
        <Column header="" style="width: 170px"><template #body="{ data, index }">
          <Button icon="pi pi-arrows-h" text size="small" v-tooltip="'Diff com a anterior'" :disabled="index === versions.length - 1" @click="diffPrev(data, index)" />
          <a :href="`/api/versions/${data.id}/download`"><Button icon="pi pi-download" text size="small" v-tooltip="'Download'" /></a>
          <GuardedButton role="operator" :icon="data.is_pinned ? 'pi pi-bookmark-fill' : 'pi pi-bookmark'" text size="small" @click="togglePin(data)" />
        </template></Column>
      </DataTable>
    </div>

    <div class="panel">
      <h2>Execuções recentes</h2>
      <DataTable :value="jobs" size="small" rowHover @row-click="(e) => openJob(e.data)" style="cursor: pointer">
        <Column header="#" field="id" style="width: 70px" />
        <Column header="Status"><template #body="{ data }"><Tag :severity="JOB_STATUS[data.status]?.severity" :value="JOB_STATUS[data.status]?.label" /></template></Column>
        <Column header="Disparo"><template #body="{ data }">{{ data.trigger === 'manual' ? `manual · ${data.requested_by || ''}` : 'agendado' }}</template></Column>
        <Column header="Início"><template #body="{ data }">{{ dt(data.started_at || data.queued_at) }}</template></Column>
        <Column header="Duração"><template #body="{ data }">{{ duration(data.duration_ms) }}</template></Column>
        <Column header="Erro"><template #body="{ data }"><span class="small err-text">{{ data.error_message }}</span></template></Column>
      </DataTable>
    </div>

    <Dialog v-model:visible="editing" header="Editar ativo" modal :style="{ width: '820px', maxWidth: '96vw' }">
      <DeviceForm v-if="editing" :device="d" @saved="saved" @cancel="editing = false" />
    </Dialog>
    <JobDialog v-model:visible="jobDialog" :jobId="jobId" />
  </div>
  <ProgressSpinner v-else />
</template>
