<script setup>
import { computed, onMounted, ref } from 'vue'
import { useConfirm } from 'primevue/useconfirm'
import { del, get, post, put } from '../../api'
import { dt, ROLES } from '../../format'

const ldapEnabled = ref(false)
const lookup = ref(null)
const looking = ref(false)
const SOURCES = [{ v: 'local', l: 'Local' }, { v: 'ldap', l: 'Active Directory' }]
async function findInAd() {
  looking.value = true
  lookup.value = null
  try {
    lookup.value = await get(`/api/admin/ldap/lookup?username=${encodeURIComponent(f.value.username.trim())}`)
    if (lookup.value.ok) {
      f.value.display_name = f.value.display_name || lookup.value.display_name || ''
      f.value.email = f.value.email || lookup.value.email || ''
      if (lookup.value.resolved_role && f.value.role_from_ldap) f.value.role = lookup.value.resolved_role
    }
  } finally { looking.value = false }
}
const canSave = computed(() => {
  if (!f.value.username) return false
  if (f.value.id) return true
  if (f.value.auth_source === 'ldap') return !!lookup.value?.ok
  return (f.value.password || '').length >= 10
})
const groupsWarn = computed(() => f.value.auth_source === 'ldap' && f.value.role_from_ldap && lookup.value?.ok && !lookup.value.resolved_role)

const confirm = useConfirm()
const rows = ref([])
const dialog = ref(false)
const f = ref({})
async function load() { rows.value = await get('/api/admin/users') }
onMounted(async () => {
  load()
  try { ldapEnabled.value = !!(await get('/api/admin/ldap', { quiet: true })).enabled } catch { /* sem AD */ }
})
function open(u) {
  f.value = u ? { ...u, password: '' } : { username: '', display_name: '', email: '', role: 'operator', is_active: true, password: '',
    auth_source: ldapEnabled.value ? 'ldap' : 'local', role_from_ldap: false }
  lookup.value = null
  dialog.value = true
}
async function save() {
  const body = { username: f.value.username, display_name: f.value.display_name || null, email: f.value.email || null, role: f.value.role,
    is_active: f.value.is_active, password: f.value.password || null, role_from_ldap: f.value.auth_source === 'ldap' ? !!f.value.role_from_ldap : null, auth_source: f.value.auth_source }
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
    <div class="page-head"><div><h1>Usuários</h1><div class="sub">Contas locais e contas do Active Directory. Usuários do AD entram com a senha do AD: cadastrados aqui (perfil fixo) ou automaticamente no primeiro login, pelo mapeamento de grupos.</div></div>
      <Button label="Novo usuário" icon="pi pi-plus" @click="open(null)" /></div>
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
    <Dialog v-model:visible="dialog" :header="f.id ? 'Editar usuário' : 'Novo usuário'" modal :style="{ width: '600px', maxWidth: '96vw' }">
      <div class="form">
        <div class="f" v-if="!f.id"><label>Origem da conta</label>
          <SelectButton v-model="f.auth_source" :options="SOURCES" optionLabel="l" optionValue="v" :allowEmpty="false" @change="lookup = null" />
          <span class="hint" v-if="f.auth_source === 'ldap' && !ldapEnabled">O Active Directory ainda não está habilitado. Configure em <router-link to="/admin/ldap">Active Directory</router-link>.</span></div>
        <div v-else><Tag :value="f.auth_source === 'ldap' ? 'Active Directory' : 'Local'" :severity="f.auth_source === 'ldap' ? 'info' : 'secondary'" /></div>

        <div class="f"><label>{{ f.auth_source === 'ldap' ? 'Usuário do AD (sAMAccountName)' : 'Usuário' }}</label>
          <div class="row nowrap"><InputText v-model="f.username" :disabled="!!f.id" style="flex: 1" @keyup.enter="f.auth_source === 'ldap' && !f.id && findInAd()" @input="lookup = null" />
            <Button v-if="f.auth_source === 'ldap' && !f.id" label="Buscar no AD" icon="pi pi-search" outlined :loading="looking" :disabled="!f.username || !ldapEnabled" @click="findInAd" /></div></div>
        <div v-if="lookup">
          <Message :severity="lookup.ok ? 'success' : 'error'" :closable="false" size="small">{{ lookup.ok ? `Encontrado: ${lookup.display_name || lookup.user_dn}` : lookup.message }}</Message>
          <dl class="kv small" v-if="lookup.ok"><dt>DN</dt><dd class="mono">{{ lookup.user_dn }}</dd>
            <dt>Grupos</dt><dd><div v-for="g in lookup.groups" :key="g.dn" class="mono">{{ g.dn }} <Tag v-if="g.role" :value="roleLabel(g.role)" severity="info" /></div>
              <span v-if="!lookup.groups.length" class="muted">nenhum</span></dd></dl>
        </div>

        <div class="row" v-if="f.auth_source === 'ldap'"><ToggleSwitch v-model="f.role_from_ldap" inputId="rl" />
          <label for="rl">Perfil definido pelos grupos do AD (recalculado a cada login)</label></div>
        <div class="two"><div class="f"><label>Perfil{{ f.auth_source === 'ldap' && f.role_from_ldap ? ' (até o próximo login)' : '' }}</label>
            <Select v-model="f.role" :options="ROLES" optionLabel="label" optionValue="value" /></div>
          <div class="f"><label>Nome</label><InputText v-model="f.display_name" /></div></div>
        <Message v-if="groupsWarn" severity="warn" :closable="false" size="small">Nenhum grupo deste usuário está mapeado e o padrão é negar acesso: com "perfil pelos grupos" ligado ele não conseguirá entrar. Desligue a opção para usar o perfil fixo acima, ou mapeie um grupo em Active Directory.</Message>
        <span class="hint" v-else-if="f.auth_source === 'ldap'">{{ f.role_from_ldap ? 'O perfil acompanha os grupos do AD.' : 'Perfil fixo: vale o escolhido aqui, mesmo sem grupo mapeado.' }} A senha é sempre a do AD; nada é guardado aqui.</span>
        <div class="f"><label>E-mail</label><InputText v-model="f.email" /></div>
        <div class="f" v-if="f.auth_source === 'local'"><label>{{ f.id ? 'Nova senha (opcional)' : 'Senha (mín. 10)' }}</label><Password v-model="f.password" toggleMask fluid autocomplete="new-password" /></div>
        <div class="row"><ToggleSwitch v-model="f.is_active" inputId="ua" /><label for="ua">Conta ativa</label></div>
        <div class="row end"><Button label="Cancelar" text @click="dialog = false" /><Button label="Salvar" icon="pi pi-check" @click="save" :disabled="!canSave" /></div>
      </div>
    </Dialog>
  </div>
</template>
