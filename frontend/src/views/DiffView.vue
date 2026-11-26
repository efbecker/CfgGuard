<script setup>
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { get } from '../api'
import { dt, scopeLabel } from '../format'

const route = useRoute()
const router = useRouter()
const data = ref(null)
const full = ref(false)
const loading = ref(false)

async function load() {
  loading.value = true
  try {
    data.value = await get(`/api/diff?left=${route.query.left}&right=${route.query.right}&full=${full.value}`)
  } finally { loading.value = false }
}
watch(() => [route.query.left, route.query.right, full.value], load, { immediate: true })

const changes = computed(() => data.value ? data.value.rows.map((r, i) => (r.t !== 'eq' && r.t !== 'skip' ? i : -1)).filter((i) => i >= 0) : [])
let cursor = -1
function jump(dir) {
  if (!changes.value.length) return
  const blocks = changes.value.filter((i, k, arr) => k === 0 || arr[k - 1] !== i - 1)
  cursor = (cursor + dir + blocks.length) % blocks.length
  document.getElementById(`r${blocks[cursor]}`)?.scrollIntoView({ block: 'center', behavior: 'smooth' })
}
function swap() { router.replace({ query: { left: route.query.right, right: route.query.left } }) }
</script>

<template>
  <div>
    <div class="page-head">
      <div><h1>Comparar versões</h1>
        <div class="sub" v-if="data">{{ data.left.hostname }} · {{ scopeLabel(data.left) }}
          <span v-if="data.left.target_id !== data.right.target_id"> ↔ {{ data.right.hostname }} · {{ scopeLabel(data.right) }}</span></div></div>
      <div class="row" v-if="data">
        <span class="stat-inline"><b style="color: var(--cg-ok)">+{{ data.added }}</b> <b style="color: var(--cg-failed)">−{{ data.removed }}</b></span>
        <Button icon="pi pi-chevron-up" text @click="jump(-1)" v-tooltip.bottom="'Alteração anterior'" :disabled="data.identical" />
        <Button icon="pi pi-chevron-down" text @click="jump(1)" v-tooltip.bottom="'Próxima alteração'" :disabled="data.identical" />
        <Button icon="pi pi-sort-alt" text @click="swap" v-tooltip.bottom="'Inverter lados'" />
        <div class="row small"><ToggleSwitch v-model="full" inputId="full" /><label for="full">Arquivo completo</label></div>
      </div>
    </div>
    <div v-if="data" class="panel diff">
      <div class="hdr">
        <div><b>Anterior</b> · {{ dt(data.left.captured_at) }} <a :href="`/api/versions/${data.left.id}/download`" class="small">download</a></div>
        <div><b>Nova</b> · {{ dt(data.right.captured_at) }} <a :href="`/api/versions/${data.right.id}/download`" class="small">download</a></div>
      </div>
      <div v-if="data.identical" class="empty"><i class="pi pi-check" /> As versões são idênticas.</div>
      <table v-else>
        <tbody>
          <template v-for="(r, i) in data.rows" :key="i">
            <tr v-if="r.t === 'skip'" class="skip"><td colspan="4" @click="full = true">⋯ {{ r.n }} linhas iguais (clique para ver o arquivo completo)</td></tr>
            <tr v-else :id="`r${i}`" :class="r.t">
              <td class="ln">{{ r.l ?? '' }}</td><td class="tx l">{{ r.lt ?? '' }}</td>
              <td class="ln">{{ r.r ?? '' }}</td><td class="tx r">{{ r.rt ?? '' }}</td>
            </tr>
          </template>
        </tbody>
      </table>
    </div>
    <ProgressSpinner v-else-if="loading" />
  </div>
</template>

<style scoped>
.diff { padding: 0; overflow: hidden; }
.hdr { display: grid; grid-template-columns: 1fr 1fr; border-bottom: 1px solid var(--cg-border); }
.hdr > div { padding: 10px 14px; } .hdr > div + div { border-left: 1px solid var(--cg-border); }
table { width: 100%; border-collapse: collapse; table-layout: fixed; font: 12.5px/1.5 ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; }
td { vertical-align: top; }
.ln { width: 56px; text-align: right; padding: 0 8px; color: var(--cg-muted); user-select: none; border-right: 1px solid var(--cg-border); }
.tx { white-space: pre-wrap; word-break: break-all; padding: 0 10px; }
.tx.l { border-right: 1px solid var(--cg-border); }
tr.del .l, tr.chg .l { background: rgba(239, 68, 68, .16); }
tr.add .r, tr.chg .r { background: rgba(34, 197, 94, .16); }
tr.add .l, tr.del .r { background: repeating-linear-gradient(45deg, transparent, transparent 4px, rgba(148,163,184,.06) 4px, rgba(148,163,184,.06) 8px); }
tr.skip td { background: rgba(6, 182, 212, .07); color: var(--p-primary-color); text-align: center; cursor: pointer; padding: 4px; font-family: inherit; }
.stat-inline { font-size: 1.05rem; margin-right: 8px; }
</style>
