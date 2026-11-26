<script setup>
import { onMounted, ref, watch } from 'vue'
import { get } from '../../api'
import { dt } from '../../format'

const rows = ref([])
const action = ref(null)
const username = ref('')
const q = ref('')
const actions = [
  { v: null, l: 'Todas as ações' }, { v: 'auth.', l: 'Login/logout' }, { v: 'config.', l: 'Visualização/download/diff de configs' },
  { v: 'credential.', l: 'Credenciais' }, { v: 'job.', l: 'Execuções manuais' }, { v: 'device.', l: 'Ativos' },
  { v: 'ldap.', l: 'AD/LDAP' }, { v: 'user.', l: 'Usuários' }, { v: 'database.', l: 'Banco de dados' }, { v: 'dbbackup.', l: 'Backup do banco' },
]
async function load() {
  const p = new URLSearchParams({ limit: 1000 })
  if (action.value) p.set('action', action.value)
  if (username.value) p.set('username', username.value)
  if (q.value) p.set('q', q.value)
  rows.value = await get('/api/admin/audit?' + p)
}
onMounted(load)
let t
watch([action, username, q], () => { clearTimeout(t); t = setTimeout(load, 300) })
</script>

<template>
  <div>
    <div class="page-head"><div><h1>Auditoria</h1><div class="sub">Registro das ações críticas dos analistas</div></div></div>
    <div class="panel">
      <div class="row" style="margin-bottom: 12px"><Select v-model="action" :options="actions" optionLabel="l" optionValue="v" placeholder="Todas as ações" />
        <InputText v-model="username" placeholder="usuário" /><InputText v-model="q" placeholder="buscar nos detalhes" class="grow" /></div>
      <DataTable :value="rows" size="small" paginator :rows="50">
        <Column header="Quando" style="width: 170px"><template #body="{ data }"><span class="small nowrap">{{ dt(data.ts) }}</span></template></Column>
        <Column field="username" header="Usuário" />
        <Column header="Ação"><template #body="{ data }"><code>{{ data.action }}</code> <i v-if="!data.success" class="pi pi-times-circle err-text" v-tooltip="'Falhou'" /></template></Column>
        <Column header="Objeto"><template #body="{ data }"><span class="small">{{ data.object_type }} {{ data.object_id }}</span></template></Column>
        <Column field="client_ip" header="IP" />
        <Column header="Detalhes"><template #body="{ data }"><span class="mono small muted">{{ JSON.stringify(data.details) === '{}' ? '' : JSON.stringify(data.details) }}</span></template></Column>
      </DataTable>
    </div>
  </div>
</template>
