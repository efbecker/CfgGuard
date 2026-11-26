<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useToast } from 'primevue/usetoast'
import { get, post } from '../api'
import { ago, HEALTH } from '../format'
import DeviceForm from '../components/DeviceForm.vue'

const route = useRoute()
const router = useRouter()
const toast = useToast()
const rows = ref([])
const loading = ref(false)
const customers = ref([])
const types = ref([])
const filters = ref({ customer_id: Number(route.query.customer_id) || null, device_type_id: null, health: route.query.health || null, q: '' })
const selected = ref([])
const dialog = ref(false)

const healthOpts = [{ v: null, l: 'Todos os status' }, ...Object.entries(HEALTH).map(([v, h]) => ({ v, l: h.label }))]

async function load() {
  loading.value = true
  const p = new URLSearchParams()
  for (const [k, v] of Object.entries(filters.value)) if (v) p.set(k, v)
  try { rows.value = await get('/api/devices?' + p) } finally { loading.value = false }
}
onMounted(async () => {
  ;[customers.value, types.value] = await Promise.all([get('/api/customers'), get('/api/device-types')])
  load()
})
let t
watch(filters, () => { clearTimeout(t); t = setTimeout(load, 250) }, { deep: true })

async function backupSelected() {
  const r = await post('/api/devices/backup', { device_ids: selected.value.map((d) => d.id) })
  toast.add({ severity: 'success', summary: 'Backup enfileirado', detail: `${r.queued} ativos na fila${r.skipped ? `, ${r.skipped} já estavam na fila` : ''}`, life: 4000 })
  selected.value = []
  setTimeout(load, 1500)
}
function saved(d) {
  dialog.value = false
  router.push(`/devices/${d.id}`)
}
const custOpts = computed(() => [{ id: null, name: 'Todos os clientes' }, ...customers.value])
const typeOpts = computed(() => [{ id: null, name: 'Todos os tipos' }, ...types.value])
</script>

<template>
  <div>
    <div class="page-head">
      <div><h1>Ativos de rede</h1><div class="sub">{{ rows.length }} ativos</div></div>
      <div class="row">
        <GuardedButton role="operator" :label="`Backup agora (${selected.length})`" icon="pi pi-play" outlined :disabled="!selected.length" @click="backupSelected" />
        <GuardedButton role="operator" label="Novo ativo" icon="pi pi-plus" @click="dialog = true" />
      </div>
    </div>
    <div class="panel">
      <div class="row" style="margin-bottom: 12px">
        <IconField class="grow"><InputIcon class="pi pi-search" /><InputText v-model="filters.q" placeholder="Buscar hostname, IP ou tag" class="w-full" /></IconField>
        <Select v-model="filters.customer_id" :options="custOpts" optionLabel="name" optionValue="id" filter placeholder="Todos os clientes" style="min-width: 200px" />
        <Select v-model="filters.device_type_id" :options="typeOpts" optionLabel="name" optionValue="id" placeholder="Todos os tipos" style="min-width: 180px" />
        <Select v-model="filters.health" :options="healthOpts" optionLabel="l" optionValue="v" placeholder="Todos os status" style="min-width: 160px" />
      </div>
      <DataTable :value="rows" v-model:selection="selected" dataKey="id" :loading="loading" size="small" paginator :rows="50"
        :rowsPerPageOptions="[50, 100, 250, 500]" sortMode="single" removableSort stripedRows
        @row-click="(e) => router.push(`/devices/${e.data.id}`)" rowHover style="cursor: pointer">
        <template #empty><div class="empty">Nenhum ativo encontrado.</div></template>
        <Column selectionMode="multiple" style="width: 3rem" />
        <Column field="health" header="Status" sortable style="width: 130px"><template #body="{ data }"><HealthTag :value="data.health" /></template></Column>
        <Column field="hostname" header="Hostname" sortable><template #body="{ data }"><b>{{ data.hostname }}</b>
          <span v-if="data.targets > 1" class="muted small"> · {{ data.targets }} alvos</span>
          <i v-if="!data.enabled" class="pi pi-ban muted" v-tooltip="'Backup desativado'" style="margin-left: 6px" /></template></Column>
        <Column field="mgmt_address" header="Endereço" sortable><template #body="{ data }"><span class="mono small">{{ data.mgmt_address }}</span></template></Column>
        <Column field="customer_code" header="Cliente" sortable />
        <Column field="device_type" header="Tipo" sortable />
        <Column header="Plataforma" sortable sortField="platform_name"><template #body="{ data }">{{ data.vendor }} {{ data.platform_name }}
          <div class="muted small">{{ data.os_version }}</div></template></Column>
        <Column field="last_success_at" header="Último backup OK" sortable><template #body="{ data }"><span class="nowrap" v-tooltip="data.last_error">{{ ago(data.last_success_at) }}</span></template></Column>
      </DataTable>
    </div>
    <Dialog v-model:visible="dialog" header="Novo ativo" modal :style="{ width: '820px', maxWidth: '96vw' }">
      <DeviceForm v-if="dialog" @saved="saved" @cancel="dialog = false" />
    </Dialog>
  </div>
</template>
