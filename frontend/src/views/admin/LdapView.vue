<script setup>
import { computed, onMounted, ref } from 'vue'
import { useToast } from 'primevue/usetoast'
import { del, get, post, put } from '../../api'
import { ROLES } from '../../format'

const toast = useToast()
const f = ref(null)
const uris = ref('')
const mappings = ref([])
const testRes = ref(null)
const loginTest = ref({ test_username: '', test_password: '' })
const loginRes = ref(null)
const newMap = ref({ group_dn: '', role: 'operator', priority: 100 })
const busy = ref(false)

async function load() {
  const r = await get('/api/admin/ldap')
  mappings.value = r.mappings
  f.value = { ...r, bind_password: '' }
  uris.value = (r.server_uris || []).join('\n')
}
onMounted(load)
function body() {
  return { enabled: f.value.enabled, server_uris: uris.value.split(/[\n,]/).map((s) => s.trim()).filter(Boolean),
    use_starttls: f.value.use_starttls, verify_tls: f.value.verify_tls, ca_cert_pem: f.value.ca_cert_pem || null,
    bind_dn: f.value.bind_dn || null, bind_password: f.value.bind_password || null, user_base_dn: f.value.user_base_dn || null,
    user_filter: f.value.user_filter, group_base_dn: f.value.group_base_dn || null, nested_groups: f.value.nested_groups,
    default_role: f.value.default_role || null, timeout_seconds: f.value.timeout_seconds }
}
const insecure = computed(() => !f.value.use_starttls && uris.value.split(/[\n,]/).map((x) => x.trim()).filter(Boolean)
  .some((u) => !u.toLowerCase().startsWith('ldaps://')))
const mappedRole = (dn) => mappings.value.find((m) => m.group_dn.toLowerCase() === dn.toLowerCase())?.role
async function mapGroup(dn, role) {
  await post('/api/admin/ldap/mappings', { group_dn: dn, role, priority: 100 })
  toast.add({ severity: 'success', summary: 'Grupo mapeado', detail: `${dn} → ${roleLabel(role)}`, life: 3000 })
  load()
}
async function lookupUser() {
  busy.value = true
  try {
    const r = await get(`/api/admin/ldap/lookup?username=${encodeURIComponent(loginTest.value.test_username)}`)
    loginRes.value = { ...r, groups: r.groups.map((g) => g.dn), message: r.message + ' (busca sem senha, com a configuração salva)' }
  } finally { busy.value = false }
}
async function save() {
  if (newMap.value.group_dn.trim()) {
    await addMap()
    toast.add({ severity: 'info', summary: 'Mapeamento adicionado', detail: 'O grupo digitado também foi salvo.', life: 3000 })
  }
  await put('/api/admin/ldap', body())
  toast.add({ severity: 'success', summary: 'Configuração do AD salva', life: 2500 })
  load()
}
async function test() {
  busy.value = true
  try { testRes.value = await post('/api/admin/ldap/test', body()) } finally { busy.value = false }
}
async function testLogin() {
  busy.value = true
  try { loginRes.value = await post('/api/admin/ldap/test-login', { ...body(), ...loginTest.value }) } finally { busy.value = false }
}
async function addMap() {
  await post('/api/admin/ldap/mappings', newMap.value)
  newMap.value = { group_dn: '', role: 'operator', priority: 100 }
  load()
}
async function delMap(m) { await del(`/api/admin/ldap/mappings/${m.id}`); load() }
const roleOpts = [{ value: null, label: 'Negar acesso' }, ...ROLES]
const roleLabel = (r) => ROLES.find((x) => x.value === r)?.label || 'negado'
</script>

<template>
  <div v-if="f">
    <div class="page-head"><div><h1>Active Directory / LDAP</h1><div class="sub">Login da equipe com a conta do AD e perfil definido por grupo</div></div>
      <div class="row"><Button label="Testar conexão" icon="pi pi-bolt" outlined :loading="busy" @click="test" /><Button label="Salvar" icon="pi pi-check" @click="save" /></div></div>
    <Message v-if="testRes" :severity="testRes.ok ? 'success' : 'error'" @close="testRes = null">{{ testRes.message }}</Message>
    <Message v-if="insecure" severity="warn" :closable="false">Há servidor sem <code>ldaps://</code> e o StartTLS está desligado: a senha dos usuários trafega sem criptografia (LDAP puro na porta 389). Use <code>ldaps://{{ uris.split('\n')[0].replace(/^ldaps?:\/\//, '') || 'dc01' }}:636</code> ou ligue o StartTLS.</Message>
    <div class="grid c2">
      <div class="panel form">
        <div class="row"><ToggleSwitch v-model="f.enabled" inputId="le" /><label for="le"><b>Autenticação via AD habilitada</b></label></div>
        <div class="f"><label>Servidores (um por linha, em ordem de preferência)</label><Textarea v-model="uris" rows="2" class="mono" placeholder="ldaps://dc01.empresa.local:636" /></div>
        <div class="row"><ToggleSwitch v-model="f.use_starttls" inputId="st" /><label for="st">StartTLS (para ldap://389)</label>
          <ToggleSwitch v-model="f.verify_tls" inputId="vt" /><label for="vt">Validar certificado</label></div>
        <div class="f"><label>Certificado da CA (PEM, opcional)</label><Textarea v-model="f.ca_cert_pem" rows="3" class="mono" placeholder="-----BEGIN CERTIFICATE-----" /></div>
        <div class="two"><div class="f"><label>Conta de serviço (bind DN ou UPN)</label><InputText v-model="f.bind_dn" placeholder="svc-cfgguard@empresa.local" /></div>
          <div class="f"><label>Senha da conta de serviço</label><Password v-model="f.bind_password" :feedback="false" toggleMask fluid :placeholder="f.has_bind_password ? '•••••• (mantida)' : ''" /></div></div>
        <div class="f"><label>Base de busca de usuários</label><InputText v-model="f.user_base_dn" placeholder="OU=Usuarios,DC=empresa,DC=local" /></div>
        <div class="f"><label>Filtro de usuário</label><InputText v-model="f.user_filter" class="mono" /></div>
        <div class="two"><div class="f"><label>Base de grupos (p/ grupos aninhados)</label><InputText v-model="f.group_base_dn" :placeholder="f.user_base_dn || 'DC=empresa,DC=local'" />
          <span class="hint">Usada só com grupos aninhados. Vazia = usa o memberOf direto do usuário.</span></div>
          <div class="f"><label>Timeout (s)</label><InputNumber v-model="f.timeout_seconds" :min="1" :max="60" /></div></div>
        <div class="row"><ToggleSwitch v-model="f.nested_groups" inputId="ng" /><label for="ng">Considerar grupos aninhados</label></div>
        <div class="f"><label>Perfil para usuários sem grupo mapeado</label><Select v-model="f.default_role" :options="roleOpts" optionLabel="label" optionValue="value" placeholder="Negar acesso" /></div>
      </div>
      <div>
        <div class="panel">
          <h2>Mapeamento de grupos → perfis</h2>
          <p class="small muted">Define o perfil de quem entra com a conta do AD. Quando o usuário pertence a vários grupos, vale o perfil mais alto.</p>
          <Message v-if="!mappings.length" :severity="f.default_role ? 'info' : 'warn'" :closable="false" size="small">
            Nenhum grupo mapeado. <template v-if="!f.default_role">Como o padrão é "Negar acesso", hoje só entram usuários do AD cadastrados em <router-link to="/admin/users">Usuários</router-link> com perfil fixo.</template>
            <template v-else>Todo usuário do AD que autenticar entra como {{ roleLabel(f.default_role) }}.</template>
            Para mapear, use o DN completo do grupo (dica: "Buscar grupos" abaixo lista os grupos reais de um usuário, com botão para mapear).</Message>
          <DataTable :value="mappings" size="small">
            <Column field="group_dn" header="Grupo (DN)"><template #body="{ data }"><span class="mono small">{{ data.group_dn }}</span></template></Column>
            <Column header="Perfil"><template #body="{ data }">{{ roleLabel(data.role) }}</template></Column>
            <Column style="width: 50px"><template #body="{ data }"><Button icon="pi pi-trash" text size="small" severity="danger" @click="delMap(data)" /></template></Column>
          </DataTable>
          <div class="row" style="margin-top: 10px"><InputText v-model="newMap.group_dn" :placeholder="`CN=NOC-Analistas,OU=Grupos,${f.user_base_dn || 'DC=empresa,DC=local'}`" class="grow mono" />
            <Select v-model="newMap.role" :options="ROLES" optionLabel="label" optionValue="value" /><Button label="Adicionar" icon="pi pi-plus" @click="addMap" :disabled="!newMap.group_dn" /></div>
        </div>
        <div class="panel form">
          <h2>Testar login de um usuário</h2>
          <div class="two"><InputText v-model="loginTest.test_username" placeholder="usuário (sAMAccountName)" /><Password v-model="loginTest.test_password" :feedback="false" toggleMask fluid placeholder="senha" /></div>
          <div class="row end"><Button label="Buscar grupos (sem senha)" icon="pi pi-search" text :loading="busy" @click="lookupUser" :disabled="!loginTest.test_username" />
            <Button label="Testar login" icon="pi pi-user" outlined :loading="busy" @click="testLogin" :disabled="!loginTest.test_username || !loginTest.test_password" /></div>
          <div v-if="loginRes">
            <Message :severity="loginRes.ok ? 'success' : 'error'" :closable="false">{{ loginRes.message }}<span v-if="loginRes.ok">. Perfil resultante: <b>{{ loginRes.resolved_role ? roleLabel(loginRes.resolved_role) : 'acesso negado' }}</b><span v-if="loginRes.role_note"> ({{ loginRes.role_note }})</span></span></Message>
            <dl class="kv small" v-if="loginRes.ok"><dt>DN</dt><dd class="mono">{{ loginRes.user_dn }}</dd><dt>Nome</dt><dd>{{ loginRes.display_name }}</dd>
              <dt>Grupos</dt><dd><div v-for="g in loginRes.groups" :key="g" class="group-row"><span class="mono">{{ g }}</span>
                <Tag v-if="mappedRole(g)" :value="roleLabel(mappedRole(g))" severity="info" />
                <span v-else class="map-btns">mapear como <a v-for="r in ROLES" :key="r.value" href="#" @click.prevent="mapGroup(g, r.value)">{{ r.label }}</a></span></div>
                <span v-if="!loginRes.groups.length" class="muted">nenhum grupo retornado</span></dd></dl>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.group-row { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; margin-bottom: 4px; }
.map-btns { font-size: .8rem; color: var(--cg-muted); }
.map-btns a { margin-left: 6px; }
</style>
