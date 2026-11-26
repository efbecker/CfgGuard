<script setup>
import { onMounted, ref } from 'vue'
import { get, post, put } from '../../api'

const types = ref([])
const platforms = ref([])
const drivers = ref([])
const templates = ref([])
const tDialog = ref(false)
const pDialog = ref(false)
const t = ref({})
const p = ref({})
async function load() {
  types.value = await get('/api/device-types')
  const pl = await get('/api/platforms')
  platforms.value = pl.items
  drivers.value = pl.drivers
  templates.value = await get('/api/command-templates')
}
onMounted(load)
function openT(x) { t.value = x ? { ...x } : { code: '', name: '', icon: 'pi-box', sort_order: 100 }; tDialog.value = true }
function openP(x) { p.value = x ? { ...x } : { vendor: '', name: '', driver: 'ssh_generic', supports_vdoms: false, default_template_id: null }; pDialog.value = true }
async function saveT() {
  const body = { code: t.value.code, name: t.value.name, icon: t.value.icon, sort_order: t.value.sort_order }
  t.value.id ? await put(`/api/device-types/${t.value.id}`, body) : await post('/api/device-types', body)
  tDialog.value = false; load()
}
async function saveP() {
  const body = { vendor: p.value.vendor, name: p.value.name, driver: p.value.driver, supports_vdoms: p.value.supports_vdoms, default_template_id: p.value.default_template_id }
  p.value.id ? await put(`/api/platforms/${p.value.id}`, body) : await post('/api/platforms', body)
  pDialog.value = false; load()
}
</script>

<template>
  <div>
    <div class="page-head"><div><h1>Tipos e plataformas</h1><div class="sub">Categorias de ativos e fabricantes/sistemas suportados</div></div></div>
    <div class="grid c2">
      <div class="panel">
        <div class="row between"><h2>Tipos de ativo</h2><GuardedButton role="admin" label="Novo" icon="pi pi-plus" size="small" @click="openT(null)" /></div>
        <DataTable :value="types" size="small">
          <Column header=""><template #body="{ data }"><i :class="`pi ${data.icon}`" /></template></Column>
          <Column field="name" header="Nome" /><Column field="code" header="Código" />
          <Column style="width: 60px"><template #body="{ data }"><GuardedButton role="admin" icon="pi pi-pencil" text size="small" @click="openT(data)" /></template></Column>
        </DataTable>
      </div>
      <div class="panel">
        <div class="row between"><h2>Plataformas</h2><GuardedButton role="admin" label="Nova" icon="pi pi-plus" size="small" @click="openP(null)" /></div>
        <DataTable :value="platforms" size="small">
          <Column field="vendor" header="Fabricante" /><Column field="name" header="Sistema" />
          <Column field="driver" header="Driver"><template #body="{ data }"><code>{{ data.driver }}</code> <Tag v-if="data.supports_vdoms" value="VDOM" severity="info" /></template></Column>
          <Column style="width: 60px"><template #body="{ data }"><GuardedButton role="admin" icon="pi pi-pencil" text size="small" @click="openP(data)" /></template></Column>
        </DataTable>
      </div>
    </div>
    <Dialog v-model:visible="tDialog" header="Tipo de ativo" modal :style="{ width: '460px' }">
      <div class="form">
        <div class="two"><div class="f"><label>Nome</label><InputText v-model="t.name" /></div><div class="f"><label>Código</label><InputText v-model="t.code" /></div></div>
        <div class="two"><div class="f"><label>Ícone (PrimeIcons)</label><InputText v-model="t.icon" /></div><div class="f"><label>Ordem</label><InputNumber v-model="t.sort_order" /></div></div>
        <div class="row end"><Button label="Salvar" icon="pi pi-check" @click="saveT" :disabled="!t.name || !t.code" /></div>
      </div>
    </Dialog>
    <Dialog v-model:visible="pDialog" header="Plataforma" modal :style="{ width: '520px' }">
      <div class="form">
        <div class="two"><div class="f"><label>Fabricante</label><InputText v-model="p.vendor" /></div><div class="f"><label>Sistema</label><InputText v-model="p.name" /></div></div>
        <div class="two"><div class="f"><label>Driver de coleta</label><Select v-model="p.driver" :options="drivers" /></div>
          <div class="f"><label>Template padrão</label><Select v-model="p.default_template_id" :options="templates" optionLabel="name" optionValue="id" showClear /></div></div>
        <div class="row"><ToggleSwitch v-model="p.supports_vdoms" inputId="vd" /><label for="vd">Suporta VDOMs</label></div>
        <div class="row end"><Button label="Salvar" icon="pi pi-check" @click="saveP" :disabled="!p.vendor || !p.name" /></div>
      </div>
    </Dialog>
  </div>
</template>
