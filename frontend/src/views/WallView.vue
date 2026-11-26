<script setup>
// Painel NOC para telão FullHD (1920x1080): sem rolagem, tempo real, tela cheia.
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { get, kioskToken } from '../api'
import { ago, scopeLabel } from '../format'
import { useLive } from '../live'

const k = new URLSearchParams(location.search).get('kiosk')
if (k) { try { sessionStorage.setItem('cfgguard.kiosk', k) } catch { /* ok */ } }
const isKiosk = !!kioskToken()

const summary = ref(null)
const targets = ref([])
const updated = ref(null)
const now = ref(new Date())
const fs = ref(false)

async function refresh() {
  const [s, t] = await Promise.all([get('/api/dashboard/summary'), get('/api/dashboard/targets')])
  summary.value = s
  targets.value = t
  updated.value = new Date()
}
const { connected } = useLive(refresh, { debounceMs: 1000, intervalS: 30 })

let clock
function onKey(e) { if (e.key === 'f' || e.key === 'F') toggleFs() }
function onFs() { fs.value = !!document.fullscreenElement }
onMounted(() => {
  document.documentElement.classList.add('app-dark')
  clock = setInterval(() => { now.value = new Date() }, 1000)
  window.addEventListener('keydown', onKey)
  document.addEventListener('fullscreenchange', onFs)
})
onBeforeUnmount(() => {
  clearInterval(clock)
  window.removeEventListener('keydown', onKey)
  document.removeEventListener('fullscreenchange', onFs)
})

function toggleFs() {
  if (document.fullscreenElement) document.exitFullscreen()
  else document.documentElement.requestFullscreen?.().catch(() => {})
}

const c = computed(() => summary.value?.counts || {})
const attention = computed(() => targets.value.filter((t) => ['failed', 'stale', 'running'].includes(t.health)))
const MAX_TILES = 24
const tiles = computed(() => attention.value.slice(0, MAX_TILES))
const extra = computed(() => Math.max(0, attention.value.length - MAX_TILES))

const customers = computed(() => {
  const map = new Map()
  for (const t of targets.value) {
    const key = t.customer_code || '—'
    if (!map.has(key)) map.set(key, { code: key, items: [], alerts: 0, crit: t.criticality })
    const g = map.get(key)
    g.items.push(t)
    if (['failed', 'stale'].includes(t.health)) g.alerts++
    g.crit = Math.min(g.crit, t.criticality)
  }
  return [...map.values()].sort((a, b) => (b.alerts - a.alerts) || (a.crit - b.crit) || a.code.localeCompare(b.code))
})

const clockStr = computed(() => now.value.toLocaleTimeString('pt-BR'))
const dateStr = computed(() => now.value.toLocaleDateString('pt-BR', { weekday: 'long', day: '2-digit', month: 'long' }))
</script>

<template>
  <div class="wall">
    <header>
      <div class="brand"><img src="/favicon.svg" alt="" /><span>CfgGuard</span><em>Painel NOC · Backups de configuração</em></div>
      <div class="hdr-right">
        <span class="live" :class="{ on: connected }"><span class="dot" />{{ connected ? 'AO VIVO' : 'RECONECTANDO' }}</span>
        <span class="upd" v-if="updated">atualizado {{ updated.toLocaleTimeString('pt-BR') }}</span>
        <div class="clock"><b>{{ clockStr }}</b><span>{{ dateStr }}</span></div>
        <button class="btn" @click="toggleFs" :title="fs ? 'Sair da tela cheia (F)' : 'Tela cheia (F)'">
          <i :class="fs ? 'pi pi-window-minimize' : 'pi pi-window-maximize'" />
        </button>
        <RouterLink v-if="!isKiosk" to="/" class="btn" title="Voltar ao portal"><i class="pi pi-times" /></RouterLink>
      </div>
    </header>

    <section class="counters" v-if="summary">
      <div class="ctr"><b>{{ c.devices }}</b><span>Ativos</span><small>{{ c.targets }} alvos de backup</small></div>
      <div class="ctr ok"><b>{{ c.ok }}</b><span>Backups OK</span><small>{{ c.changed }} com alteração</small></div>
      <div class="ctr failed" :class="{ blink: c.failed > 0 }"><b>{{ c.failed }}</b><span>Falhas</span><small>{{ summary.queue.failed_24h }} jobs falhos em 24h</small></div>
      <div class="ctr stale"><b>{{ c.stale }}</b><span>Atrasados</span><small>sem sucesso há &gt; {{ summary.stale_after_hours }}h</small></div>
      <div class="ctr running"><b>{{ summary.queue.running }}</b><span>Em execução</span><small>{{ summary.queue.queued }} na fila</small></div>
      <div class="ctr unknown"><b>{{ c.unknown }}</b><span>Sem backup</span><small>nunca coletados</small></div>
    </section>

    <div class="body" v-if="summary">
      <div class="left">
        <div class="sec-title"><i class="pi pi-exclamation-triangle" /> Atenção <span>{{ attention.length }}</span></div>
        <div v-if="!attention.length" class="allgood"><i class="pi pi-check-circle" /> Todos os backups em dia</div>
        <div v-else class="tiles">
          <div v-for="t in tiles" :key="t.target_id" class="tile" :class="t.health">
            <div class="t1"><b>{{ t.hostname }}</b><span class="cust">{{ t.customer_code }}</span></div>
            <div class="t2"><span>{{ t.scope === 'device' ? t.device_type : scopeLabel(t) }}</span>
              <span>{{ t.health === 'running' ? 'executando…' : 'último OK ' + ago(t.last_success_at) }}</span></div>
            <div class="t3" v-if="t.last_error && t.health !== 'running'">{{ t.last_error }}</div>
          </div>
          <div v-if="extra" class="tile more">+{{ extra }} outros alertas</div>
        </div>

        <div class="sec-title"><i class="pi pi-building" /> Clientes <span>{{ customers.length }}</span></div>
        <div class="custs">
          <div v-for="g in customers" :key="g.code" class="cust-card" :class="{ bad: g.alerts }">
            <div class="ch"><b>{{ g.code }}</b><span>{{ g.alerts ? `${g.alerts} alerta${g.alerts > 1 ? 's' : ''}` : `${g.items.length} OK` }}</span></div>
            <div class="dots"><span v-for="t in g.items" :key="t.target_id" class="dot" :class="t.health"
              :title="`${t.hostname}${t.vdom_name ? ' / ' + t.vdom_name : ''}`" /></div>
          </div>
        </div>
      </div>
      <aside class="right">
        <div class="sec-title"><i class="pi pi-pencil" /> Alterações recentes</div>
        <div v-if="!summary.recent_changes.length" class="muted">Nenhuma alteração detectada.</div>
        <div v-for="v in summary.recent_changes.slice(0, 12)" :key="v.id" class="chg">
          <b>{{ v.hostname }}</b><span v-if="v.vdom_name"> / {{ v.vdom_name }}</span>
          <div><span class="add">+{{ v.lines_added }}</span> <span class="rem">−{{ v.lines_removed }}</span> · {{ ago(v.captured_at) }}</div>
        </div>
        <div class="legend">
          <span><i class="dot ok" /> OK</span><span><i class="dot changed" /> Alterado</span><span><i class="dot failed" /> Falha</span>
          <span><i class="dot stale" /> Atrasado</span><span><i class="dot running" /> Executando</span><span><i class="dot unknown" /> Sem backup</span>
        </div>
      </aside>
    </div>
    <div v-else class="loading"><ProgressSpinner /></div>
  </div>
</template>

<style scoped>
.wall { height: 100vh; overflow: hidden; display: flex; flex-direction: column; background: #050913; color: #e2e8f0; padding: 14px 20px; gap: 12px; }
header { display: flex; justify-content: space-between; align-items: center; height: 56px; }
.brand { display: flex; align-items: center; gap: 12px; font-size: 1.6rem; font-weight: 700; }
.brand img { width: 40px; }
.brand em { font-style: normal; font-weight: 400; font-size: 1rem; color: #64748b; margin-left: 8px; }
.hdr-right { display: flex; align-items: center; gap: 18px; }
.live { display: flex; align-items: center; gap: 8px; font-weight: 700; letter-spacing: .1em; font-size: .85rem; color: #f59e0b; }
.live.on { color: #22c55e; }
.live .dot { width: 12px; height: 12px; background: currentColor; animation: pulse 2s infinite; }
.upd { color: #64748b; font-size: .85rem; }
.clock { display: flex; flex-direction: column; align-items: flex-end; line-height: 1.1; }
.clock b { font-size: 1.9rem; font-variant-numeric: tabular-nums; }
.clock span { color: #64748b; font-size: .85rem; text-transform: capitalize; }
.btn { background: #0f172a; border: 1px solid #1e293b; color: #cbd5e1; width: 44px; height: 44px; border-radius: 10px; cursor: pointer; display: grid; place-items: center; font-size: 1.1rem; }
.btn:hover { background: #1e293b; text-decoration: none; }
.counters { display: grid; grid-template-columns: repeat(6, 1fr); gap: 12px; }
.ctr { background: #0b1222; border: 1px solid #1e293b; border-radius: 12px; padding: 12px 18px; display: flex; flex-direction: column; border-top: 5px solid #475569; }
.ctr b { font-size: 3.2rem; line-height: 1; font-variant-numeric: tabular-nums; }
.ctr span { font-size: 1.05rem; font-weight: 600; margin-top: 4px; }
.ctr small { color: #64748b; }
.ctr.ok { border-top-color: var(--cg-ok); } .ctr.ok b { color: var(--cg-ok); }
.ctr.failed { border-top-color: var(--cg-failed); } .ctr.failed b { color: var(--cg-failed); }
.ctr.stale { border-top-color: var(--cg-stale); } .ctr.stale b { color: var(--cg-stale); }
.ctr.running { border-top-color: var(--cg-running); } .ctr.running b { color: var(--cg-running); }
.ctr.blink { animation: glow 1.6s infinite; }
.body { flex: 1; min-height: 0; display: grid; grid-template-columns: 1fr 360px; gap: 14px; }
.left { min-height: 0; display: flex; flex-direction: column; gap: 10px; overflow: hidden; }
.sec-title { font-size: 1rem; font-weight: 700; text-transform: uppercase; letter-spacing: .06em; color: #94a3b8; display: flex; gap: 8px; align-items: center; }
.sec-title span { background: #1e293b; border-radius: 999px; padding: 0 10px; color: #e2e8f0; }
.allgood { background: rgba(34,197,94,.08); border: 1px solid rgba(34,197,94,.3); color: #4ade80; font-size: 1.5rem; font-weight: 600; padding: 18px; border-radius: 12px; display: flex; gap: 12px; align-items: center; }
.tiles { display: grid; grid-template-columns: repeat(auto-fill, minmax(270px, 1fr)); gap: 8px; max-height: 44vh; overflow: hidden; }
.tile { background: #0b1222; border: 1px solid #1e293b; border-left: 6px solid #475569; border-radius: 10px; padding: 8px 12px; min-width: 0; }
.tile.failed { border-left-color: var(--cg-failed); background: linear-gradient(90deg, rgba(239,68,68,.14), #0b1222 60%); }
.tile.stale { border-left-color: var(--cg-stale); background: linear-gradient(90deg, rgba(245,158,11,.12), #0b1222 60%); }
.tile.running { border-left-color: var(--cg-running); }
.tile.more { display: grid; place-items: center; color: #94a3b8; font-weight: 600; }
.t1 { display: flex; justify-content: space-between; gap: 8px; }
.t1 b { font-size: 1.05rem; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.t1 .cust { color: #67e8f9; font-weight: 600; font-size: .85rem; }
.t2 { display: flex; justify-content: space-between; color: #94a3b8; font-size: .82rem; }
.t3 { color: #fca5a5; font-size: .78rem; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; margin-top: 2px; }
.custs { flex: 1; min-height: 0; display: grid; grid-template-columns: repeat(auto-fill, minmax(210px, 1fr)); grid-auto-rows: min-content; gap: 8px; overflow: hidden; align-content: start; }
.cust-card { background: #0b1222; border: 1px solid #1e293b; border-radius: 10px; padding: 8px 10px; }
.cust-card.bad { border-color: rgba(239,68,68,.6); }
.ch { display: flex; justify-content: space-between; margin-bottom: 6px; }
.ch span { color: #64748b; font-size: .8rem; }
.cust-card.bad .ch span { color: #f87171; font-weight: 600; }
.dots { display: flex; flex-wrap: wrap; gap: 4px; }
.dots .dot { width: 12px; height: 12px; border-radius: 3px; }
.right { background: #0b1222; border: 1px solid #1e293b; border-radius: 12px; padding: 14px; overflow: hidden; display: flex; flex-direction: column; gap: 8px; }
.chg { border-bottom: 1px solid #1e293b; padding-bottom: 6px; font-size: .9rem; }
.chg div { color: #64748b; font-size: .8rem; }
.add { color: var(--cg-ok); } .rem { color: var(--cg-failed); }
.legend { margin-top: auto; display: grid; grid-template-columns: 1fr 1fr; gap: 6px; color: #94a3b8; font-size: .8rem; }
.legend .dot { width: 10px; height: 10px; border-radius: 3px; margin-right: 4px; vertical-align: middle; }
.loading { flex: 1; display: grid; place-items: center; }
.muted { color: #64748b; }
@keyframes pulse { 0%, 100% { opacity: 1 } 50% { opacity: .35 } }
@keyframes glow { 0%, 100% { box-shadow: 0 0 0 0 rgba(239,68,68,0) } 50% { box-shadow: 0 0 24px 2px rgba(239,68,68,.35) } }
</style>
