<script setup>
import { onMounted, ref } from 'vue'
import { useConfirm } from 'primevue/useconfirm'
import { del, get, post, put } from '../../api'
import { dt, ROLES } from '../../format'

const confirm = useConfirm()
const rows = ref([])
const dialog = ref(false)
const f = ref({})
async function load() { rows.value = await get('/api/admin/users') }
onMounted(load)
function open(u) { f.value = u ? { ...u, password: '' } : { username: '', display_name: '', email: '', role: 'operator', is_active: true, password: '', auth_source: 'local' }; dialog.value = true }
async function save() {
  const body = { username: f.value.username, display_name: f.value.display_name || null, email: f.value.email || null, role: f.value.role,
    is_active: f.value.is_active, password: f.value.password || null, role_from_ldap: f.value.auth_source === 'ldap' ? f.value.role_from_ldap : null }
  f.value.id ? await put(`/api/admin/users/${f.value.id}`, body) : await post('/api/admin/users', body)
  dialog.value = false; load()
}
function remove(u) {
  confirm.require({ header: 'Excluir usuário', message: `Excluir ${u.username}? Usuários com histórico são apenas desativados.`,
    acceptProps: { label: 'Excluir', severity: 'danger' }, rejectProps: { label: 'Cancelar', text: true },
    accept: async () => { await del(`/api/admin/users/${u.id}`); load() } })
}
const roleLabel = (r) => ROLES.find((x) => x.value === r)?.label
</script>

<template>
  <div>
    <div class="page-head"><div><h1>Usuários</h1><div class="sub">Contas locais e contas do AD (criadas automaticamente no primeiro login)</div></div>
      <Button label="Novo usuário local" icon="pi pi-plus" @click="open(null)" /></div>
    <div class="panel">
      <DataTable :value="rows" size="small">
        <Column field="username" header="Usuário"><template #body="{ data }"><b>{{ data.username }}</b><div class="small muted">{{ data.display_name }}</div></template></Column>
        <Column header="Origem"><template #body="{ data }"><Tag :value="data.auth_source === 'ldap' ? 'Active Directory' : 'Local'" :severity="data.auth_source === 'ldap' ? 'info' : 'secondary'" /></template></Column>
        <Column header="Perfil"><template #body="{ data }">{{ roleLabel(data.role) }}<span v-if="data.role_from_ldap" class="muted small"> (via grupo AD)</span></template></Column>
        <Column header="Ativo"><template #body="{ data }"><i :class="data.is_active ? 'pi pi-check' : 'pi pi-ban'" /></template></Column>
        <Column header="Último login"><template #body="{ data }">{{ dt(data.last_login_at) }}</template></Column>
        <Column style="width: 100px"><template #body="{ data }"><Button icon="pi pi-pencil" text size="small" @click="open(data)" />
          <Button icon="pi pi-trash" text size="small" severity="danger" @click="remove(data)" /></template></Column>
      </DataTable>
    </div>
    <Dialog v-model:visible="dialog" :header="f.id ? 'Editar usuário' : 'Novo usuário local'" modal :style="{ width: '520px' }">
      <div class="form">
        <div class="two"><div class="f"><label>Usuário</label><InputText v-model="f.username" :disabled="!!f.id" /></div>
          <div class="f"><label>Perfil</label><Select v-model="f.role" :options="ROLES" optionLabel="label" optionValue="value" /></div></div>
        <div class="two"><div class="f"><label>Nome</label><InputText v-model="f.display_name" /></div><div class="f"><label>E-mail</label><InputText v-model="f.email" /></div></div>
        <div class="f" v-if="f.auth_source === 'local'"><label>{{ f.id ? 'Nova senha (opcional)' : 'Senha (mín. 10)' }}</label><Password v-model="f.password" toggleMask fluid autocomplete="new-password" /></div>
        <div class="row" v-if="f.auth_source === 'ldap'"><ToggleSwitch v-model="f.role_from_ldap" inputId="rl" /><label for="rl">Perfil definido pelos grupos do AD a cada login</label></div>
        <div class="row"><ToggleSwitch v-model="f.is_active" inputId="ua" /><label for="ua">Conta ativa</label></div>
        <div class="row end"><Button label="Salvar" icon="pi pi-check" @click="save" :disabled="!f.username" /></div>
      </div>
    </Dialog>
  </div>
</template>
