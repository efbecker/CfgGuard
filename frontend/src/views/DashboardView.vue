<script setup>
import { computed, ref } from 'vue'
import { get } from '../api'
import { ago, scopeLabel } from '../format'
import { useLive } from '../live'

const summary = ref(null)
const targets = ref([])

async function refresh() {
  const [s, t] = await Promise.all([get('/api/dashboard/summary'), get('/api/dashboard/targets')])
  summary.value = s
  targets.value = t
}
const { connected } = useLive(refresh)

const problems = computed(() => targets.value.filter((t) => ['failed', 'stale'].includes(t.health)))
const running = computed(() => targets.value.filter((t) => t.health === 'running'))
const c = computed(() => summary.value?.counts || {})
</script>

<template>
  <div>
    <div class="page-head">
      <div><h1>Visão geral</h1><div class="sub">Saúde dos backups de configuração
        <span class="live" :class="{ on: connected }"><span class="dot" /> {{ connected ? 'ao vivo' : 'reconectando' }}</span></div></div>
      <div class="row">
        <RouterLink to="/wall"><Button label="Abrir Painel NOC" icon="pi pi-desktop" outlined /></RouterLink>
        <RouterLink to="/devices"><Button label="Ativos" icon="pi pi-server" /></RouterLink>
      </div>
    </div>

    <div class="grid c4" v-if="summary">
      <div class="stat"><span class="n">{{ c.devices }}</span><span class="l">Ativos monitorados · {{ c.targets }} alvos</span></div>
      <div class="stat ok"><span class="n">{{ c.ok }}</span><span class="l">Backups OK ({{ c.changed }} com alteração recente)</span></div>
      <div class="stat failed"><span class="n">{{ (c.failed || 0) + (c.stale || 0) }}</span><span class="l">Alertas · {{ c.failed }} falhas, {{ c.stale }} atrasados</span></div>
      <div class="stat running"><span class="n">{{ summary.queue.running }}</span><span class="l">Em execução · {{ summary.queue.queued }} na fila</span></div>
    </div>

    <div class="grid c3" style="margin-top: 16px" v-if="summary">
      <div class="panel" style="grid-column: span 2">
        <h2><i class="pi pi-exclamation-triangle" style="color: var(--cg-failed)" /> Alertas ({{ problems.length }})</h2>
        <DataTable :value="problems" size="small" scrollable scrollHeight="420px" :rows="200">
          <template #empty><div class="empty"><i class="pi pi-check-circle" style="color: var(--cg-ok)" /> Nenhum alerta. Todos os backups em dia.</div></template>
          <Column header="Status" style="width: 120px"><template #body="{ data }"><HealthTag :value="data.health" /></template></Column>
          <Column header="Ativo"><template #body="{ data }"><RouterLink :to="`/devices/${data.device_id}`">{{ data.hostname }}</RouterLink>
            <span v-if="data.scope !== 'device'" class="muted small"> · {{ scopeLabel(data) }}</span></template></Column>
          <Column field="customer_code" header="Cliente" style="width: 110px" />
          <Column header="Último sucesso" style="width: 140px"><template #body="{ data }"><span class="nowrap">{{ ago(data.last_success_at) }}</span></template></Column>
          <Column header="Erro"><template #body="{ data }"><span class="small err-text">{{ data.last_error }}</span></template></Column>
        </DataTable>
      </div>
      <div class="panel">
        <h2><i class="pi pi-pencil" /> Alterações recentes</h2>
        <div v-if="!summary.recent_changes.length" class="empty">Nenhuma alteração detectada ainda.</div>
        <div v-for="v in summary.recent_changes" :key="v.id" class="chg">
          <div><RouterLink :to="`/versions/${v.id}?diff=1`">{{ v.hostname }}</RouterLink>
            <span v-if="v.scope !== 'device'" class="muted small"> · {{ scopeLabel(v) }}</span></div>
          <div class="small"><span style="color: var(--cg-ok)">+{{ v.lines_added }}</span> <span style="color: var(--cg-failed)">−{{ v.lines_removed }}</span>
            <span class="muted"> · {{ ago(v.captured_at) }}</span></div>
        </div>
      </div>
    </div>

    <div class="panel" v-if="summary" style="margin-top: 16px">
      <h2>Por cliente</h2>
      <div class="custs">
        <RouterLink v-for="cu in summary.customers" :key="cu.customer_id" :to="`/devices?customer_id=${cu.customer_id}`" class="cust" :class="{ bad: cu.alerts > 0 }">
          <b>{{ cu.customer_code }}</b><span>{{ cu.targets }} alvos</span><span v-if="cu.alerts" class="err-text">{{ cu.alerts }} alertas</span>
        </RouterLink>
      </div>
      <div v-if="running.length" class="muted small" style="margin-top: 10px"><i class="pi pi-spin pi-spinner" /> Executando agora: {{ running.map((r) => r.hostname).join(', ') }}</div>
    </div>
  </div>
</template>

<style scoped>
.live { margin-left: 8px; font-size: .8rem; color: var(--cg-muted); }
.live .dot { background: var(--cg-stale); }
.live.on .dot { background: var(--cg-ok); box-shadow: 0 0 0 3px rgba(34,197,94,.2); }
.chg { padding: 8px 0; border-bottom: 1px solid var(--cg-border); }
.chg:last-child { border: 0; }
.custs { display: grid; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); gap: 8px; }
.cust { display: flex; flex-direction: column; padding: 10px 12px; border-radius: 8px; border: 1px solid var(--cg-border); color: var(--cg-text); font-size: .85rem; border-left: 4px solid var(--cg-ok); }
.cust.bad { border-left-color: var(--cg-failed); }
.cust:hover { text-decoration: none; background: rgba(6,182,212,.06); }
</style>
