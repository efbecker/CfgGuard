<script setup>
import { onMounted, ref } from 'vue'
import { useToast } from 'primevue/usetoast'
import { useConfirm } from 'primevue/useconfirm'
import { del, get, post, put } from '../../api'
import { dt } from '../../format'

const toast = useToast()
const confirm = useConfirm()
const schedules = ref([])
const policies = ref([])
const sDialog = ref(false)
const pDialog = ref(false)
const s = ref({})
const p = ref({})
const presets = [
  { l: 'Diário 02:00', v: '0 2 * * *' }, { l: 'Diário 22:00', v: '0 22 * * *' }, { l: 'A cada 6 horas', v: '0 */6 * * *' },
  { l: 'A cada hora', v: '0 * * * *' }, { l: 'Semanal (dom 03:00)', v: '0 3 * * 0' }, { l: 'Dias úteis 07:00', v: '0 7 * * 1-5' },
]
async function load() {
  ;[schedules.value, policies.value] = await Promise.all([get('/api/admin/schedules'), get('/api/admin/retention-policies')])
}
onMounted(load)
function openS(x) { s.value = x ? { ...x } : { name: '', cron_expr: '0 2 * * *', timezone: 'America/Sao_Paulo', jitter_seconds: 300, enabled: true }; sDialog.value = true }
function openP(x) { p.value = x ? { ...x } : { name: '', keep_days: 365, keep_versions: null, min_versions: 5 }; pDialog.value = true }
async function saveS() {
  const body = { name: s.value.name, cron_expr: s.value.cron_expr, timezone: s.value.timezone, jitter_seconds: s.value.jitter_seconds, enabled: s.value.enabled }
  s.value.id ? await put(`/api/admin/schedules/${s.value.id}`, body) : await post('/api/admin/schedules', body)
  sDialog.value = false; load()
}
async function saveP() {
  const body = { name: p.value.name, keep_days: p.value.keep_days || null, keep_versions: p.value.keep_versions || null, min_versions: p.value.min_versions || 1 }
  p.value.id ? await put(`/api/admin/retention-policies/${p.value.id}`, body) : await post('/api/admin/retention-policies', body)
  pDialog.value = false; load()
}
async function runNow(x) {
  const r = await post(`/api/admin/schedules/${x.id}/run`)
  toast.add({ severity: 'success', summary: 'Agenda disparada', detail: `${r.queued} backups enfileirados`, life: 4000 })
}
async function purge() {
  const r = await post('/api/admin/retention/run')
  toast.add({ severity: 'info', summary: 'Expurgo enfileirado', detail: `Execução #${r.job_id} — veja o resultado em Execuções`, life: 5000 })
}
async function setDefault(key, id) {
  await put('/api/admin/settings', { [key]: id })
  toast.add({ severity: 'success', summary: 'Padrão atualizado', life: 2000 })
  load()
}
function remove(url) {
  confirm.require({ header: 'Excluir', message: 'Confirmar exclusão?', acceptProps: { label: 'Excluir', severity: 'danger' },
    rejectProps: { label: 'Cancelar', text: true }, accept: async () => { await del(url); load() } })
}
</script>

<template>
  <div>
    <div class="page-head"><div><h1>Agendas e retenção</h1><div class="sub">Quando os backups rodam e por quanto tempo as versões são mantidas</div></div></div>
    <div class="panel">
      <div class="row between"><h2>Agendas de backup</h2><GuardedButton role="admin" label="Nova agenda" icon="pi pi-plus" size="small" @click="openS(null)" /></div>
      <DataTable :value="schedules" size="small">
        <Column header="Nome"><template #body="{ data }"><b>{{ data.name }}</b> <Tag v-if="data.is_default" value="padrão" /></template></Column>
        <Column header="Cron"><template #body="{ data }"><code>{{ data.cron_expr }}</code> <span class="muted small">{{ data.timezone }}</span></template></Column>
        <Column field="device_count" header="Ativos" />
        <Column header="Próxima execução"><template #body="{ data }">{{ data.enabled ? dt(data.next_run_at) : 'desativada' }}</template></Column>
        <Column header="Última"><template #body="{ data }">{{ dt(data.last_run_at) }}</template></Column>
        <Column style="width: 210px"><template #body="{ data }">
          <GuardedButton role="operator" icon="pi pi-play" text size="small" v-tooltip="'Executar agora'" @click="runNow(data)" />
          <GuardedButton role="admin" icon="pi pi-star" text size="small" v-tooltip="'Tornar padrão'" :disabled="data.is_default" @click="setDefault('backup.default_schedule_id', data.id)" />
          <GuardedButton role="admin" icon="pi pi-pencil" text size="small" @click="openS(data)" />
          <GuardedButton role="admin" icon="pi pi-trash" text size="small" severity="danger" :disabled="data.is_default" @click="remove(`/api/admin/schedules/${data.id}`)" /></template></Column>
      </DataTable>
    </div>
    <div class="panel">
      <div class="row between"><h2>Políticas de retenção</h2>
        <div class="row"><GuardedButton role="admin" label="Executar expurgo agora" icon="pi pi-eraser" size="small" outlined @click="purge" />
          <GuardedButton role="admin" label="Nova política" icon="pi pi-plus" size="small" @click="openP(null)" /></div></div>
      <p class="small muted">A política é resolvida por VDOM/alvo → ativo → padrão global. Versões fixadas e as N mais recentes (mínimo) nunca são apagadas. O expurgo automático roda diariamente (Configurações gerais).</p>
      <DataTable :value="policies" size="small">
        <Column header="Nome"><template #body="{ data }"><b>{{ data.name }}</b> <Tag v-if="data.is_default" value="padrão global" /></template></Column>
        <Column header="Manter por"><template #body="{ data }">{{ data.keep_days ? `${data.keep_days} dias` : '—' }}</template></Column>
        <Column header="Máx. versões"><template #body="{ data }">{{ data.keep_versions || '—' }}</template></Column>
        <Column field="min_versions" header="Mínimo garantido" />
        <Column field="device_count" header="Ativos com override" />
        <Column style="width: 170px"><template #body="{ data }">
          <GuardedButton role="admin" icon="pi pi-star" text size="small" v-tooltip="'Tornar padrão global'" :disabled="data.is_default" @click="setDefault('retention.default_policy_id', data.id)" />
          <GuardedButton role="admin" icon="pi pi-pencil" text size="small" @click="openP(data)" />
          <GuardedButton role="admin" icon="pi pi-trash" text size="small" severity="danger" :disabled="data.is_default" @click="remove(`/api/admin/retention-policies/${data.id}`)" /></template></Column>
      </DataTable>
    </div>
    <Dialog v-model:visible="sDialog" header="Agenda" modal :style="{ width: '560px' }">
      <div class="form">
        <div class="f"><label>Nome</label><InputText v-model="s.name" /></div>
        <div class="f"><label>Expressão cron (min hora dia mês dia-da-semana)</label><InputText v-model="s.cron_expr" class="mono" />
          <div class="row small"><Button v-for="pr in presets" :key="pr.v" :label="pr.l" size="small" text @click="s.cron_expr = pr.v" /></div></div>
        <div class="two"><div class="f"><label>Fuso horário</label><InputText v-model="s.timezone" /></div>
          <div class="f"><label>Espalhamento (segundos)</label><InputNumber v-model="s.jitter_seconds" :min="0" :max="21600" />
            <span class="hint">Distribui os backups dentro da janela para não sobrecarregar.</span></div></div>
        <div class="row"><ToggleSwitch v-model="s.enabled" inputId="se" /><label for="se">Habilitada</label></div>
        <div class="row end"><Button label="Salvar" icon="pi pi-check" @click="saveS" :disabled="!s.name || !s.cron_expr" /></div>
      </div>
    </Dialog>
    <Dialog v-model:visible="pDialog" header="Política de retenção" modal :style="{ width: '520px' }">
      <div class="form">
        <div class="f"><label>Nome</label><InputText v-model="p.name" /></div>
        <div class="three"><div class="f"><label>Dias</label><InputNumber v-model="p.keep_days" :min="1" placeholder="—" /></div>
          <div class="f"><label>Máx. versões</label><InputNumber v-model="p.keep_versions" :min="1" placeholder="—" /></div>
          <div class="f"><label>Mínimo garantido</label><InputNumber v-model="p.min_versions" :min="1" /></div></div>
        <span class="hint">Preencha dias e/ou número de versões. Versões que violarem qualquer limite são expurgadas.</span>
        <div class="row end"><Button label="Salvar" icon="pi pi-check" @click="saveP" :disabled="!p.name || (!p.keep_days && !p.keep_versions)" /></div>
      </div>
    </Dialog>
  </div>
</template>
