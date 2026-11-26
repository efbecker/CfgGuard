<script setup>
import { onMounted, ref } from 'vue'
import { useConfirm } from 'primevue/useconfirm'
import { del, get, post, put } from '../api'

const confirm = useConfirm()
const rows = ref([])
const dialog = ref(false)
const f = ref({})
const q = ref('')

async function load() { rows.value = await get('/api/customers') }
onMounted(load)
const codeTouched = ref(false)
// mesmo algoritmo do servidor: "Armazém Cloud S.A." -> "ARMAZEM-CLOUD-SA" (o servidor garante que é único)
function slug(name) {
  return (name || '').normalize('NFKD').replace(/[\u0300-\u036f]/g, '').toUpperCase().replace(/\./g, '')
    .replace(/[^A-Z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 24).replace(/-+$/, '')
}
function open(c) {
  f.value = c ? { ...c } : { code: '', name: '', criticality: 3, notes: '', is_active: true }
  codeTouched.value = !!c
  dialog.value = true
}
function onName() { if (!codeTouched.value) f.value.code = slug(f.value.name) }
function onCode() { codeTouched.value = !!f.value.code; f.value.code = (f.value.code || '').toUpperCase() }
async function save() {
  const body = { code: f.value.code || null, name: f.value.name, criticality: f.value.criticality, notes: f.value.notes || null, is_active: f.value.is_active }
  if (f.value.id) await put(`/api/customers/${f.value.id}`, body)
  else await post('/api/customers', body)
  dialog.value = false
  load()
}
function remove(c) {
  confirm.require({ header: 'Excluir cliente', message: `Excluir ${c.name}? Só é possível se não houver ativos vinculados.`,
    acceptProps: { label: 'Excluir', severity: 'danger' }, rejectProps: { label: 'Cancelar', text: true },
    accept: async () => { await del(`/api/customers/${c.id}`); load() } })
}
const crits = [{ v: 1, l: '1 · Crítica' }, { v: 2, l: '2 · Alta' }, { v: 3, l: '3 · Média' }, { v: 4, l: '4 · Baixa' }]
</script>

<template>
  <div>
    <div class="page-head">
      <div><h1>Clientes</h1><div class="sub">Estrutura organizacional para agrupar e localizar ativos (clientes não acessam o portal)</div></div>
      <GuardedButton role="operator" label="Novo cliente" icon="pi pi-plus" @click="open(null)" />
    </div>
    <div class="panel">
      <IconField style="margin-bottom: 12px"><InputIcon class="pi pi-search" /><InputText v-model="q" placeholder="Filtrar" /></IconField>
      <DataTable :value="rows.filter((r) => !q || (r.name + r.code).toLowerCase().includes(q.toLowerCase()))" size="small" paginator :rows="50" sortField="name" :sortOrder="1">
        <Column field="code" header="Código" sortable><template #body="{ data }"><b>{{ data.code }}</b></template></Column>
        <Column field="name" header="Nome" sortable />
        <Column field="criticality" header="Criticidade" sortable />
        <Column field="device_count" header="Ativos" sortable><template #body="{ data }"><RouterLink :to="`/devices?customer_id=${data.id}`">{{ data.device_count }}</RouterLink></template></Column>
        <Column field="alert_count" header="Alertas" sortable><template #body="{ data }"><Tag v-if="data.alert_count" severity="danger" :value="data.alert_count" /><span v-else class="muted">0</span></template></Column>
        <Column header="Ativo"><template #body="{ data }"><i :class="data.is_active ? 'pi pi-check' : 'pi pi-minus'" /></template></Column>
        <Column style="width: 110px"><template #body="{ data }">
          <GuardedButton role="operator" icon="pi pi-pencil" text size="small" @click="open(data)" />
          <GuardedButton role="admin" icon="pi pi-trash" text size="small" severity="danger" @click="remove(data)" /></template></Column>
      </DataTable>
    </div>
    <Dialog v-model:visible="dialog" :header="f.id ? 'Editar cliente' : 'Novo cliente'" modal :style="{ width: '520px' }">
      <div class="form">
        <div class="f"><label>Nome *</label><InputText v-model="f.name" @input="onName" autofocus /></div>
        <div class="two"><div class="f"><label>Código</label><InputText v-model="f.code" @input="onCode" placeholder="gerado a partir do nome" class="mono" />
            <span class="hint">Gerado automaticamente; edite se quiser uma sigla.</span></div>
          <div class="f"><label>Criticidade padrão</label><Select v-model="f.criticality" :options="crits" optionLabel="l" optionValue="v" /></div></div>
        <div class="f"><label>Observações</label><Textarea v-model="f.notes" rows="3" /></div>
        <div class="row"><ToggleSwitch v-model="f.is_active" inputId="ia" /><label for="ia">Ativo</label></div>
        <div class="row end"><Button label="Cancelar" text @click="dialog = false" /><Button label="Salvar" icon="pi pi-check" @click="save" :disabled="!f.name" /></div>
      </div>
    </Dialog>
  </div>
</template>
