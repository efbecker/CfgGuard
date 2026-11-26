<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { get, post, put } from '../api'
import { CRED_KINDS, dt } from '../format'

const props = defineProps({ device: { type: Object, default: null } })
const emit = defineEmits(['saved', 'cancel'])

const blank = { customer_id: null, device_type_id: null, platform_id: null, hostname: '', mgmt_address: '', port: null,
  collection_method: 'ssh', credential_id: null, command_template_id: null, api_verify_tls: false, schedule_id: null,
  retention_policy_id: null, criticality: null, site: '', tags: [], enabled: true, notes: '' }
const f = ref({ ...blank })
const tagsText = ref('')
const opts = ref({ customers: [], types: [], platforms: [], creds: [], templates: [], schedules: [], policies: [] })
const busy = ref(false)
const credsDenied = ref(false)

onMounted(async () => {
  const [customers, types, platforms, templates, schedules, policies] = await Promise.all([
    get('/api/customers'), get('/api/device-types'), get('/api/platforms'), get('/api/command-templates'),
    get('/api/admin/schedules'), get('/api/admin/retention-policies')])
  let creds = []
  try { creds = await get('/api/credentials', { quiet: true }) } catch { credsDenied.value = true }
  opts.value = { customers, types, platforms: platforms.items, creds, templates, schedules, policies }
  if (props.device) {
    for (const k of Object.keys(blank)) f.value[k] = props.device[k] ?? blank[k]
    tagsText.value = (props.device.tags || []).join(', ')
  }
})

const platform = computed(() => opts.value.platforms.find((p) => p.id === f.value.platform_id))
watch(() => f.value.platform_id, () => {
  if (platform.value) f.value.collection_method = platform.value.driver === 'fortios_api' ? 'api' : 'ssh'
})
const credOptions = computed(() => opts.value.creds.filter((c) =>
  f.value.collection_method === 'api' ? c.kind === 'api_token' : ['ssh_password', 'ssh_key'].includes(c.kind)))
const templateOptions = computed(() => [{ id: null, name: '— padrão da plataforma —' },
  ...opts.value.templates.filter((t) => !t.platform_id || !f.value.platform_id || t.platform_id === f.value.platform_id)])
const scheduleOptions = computed(() => [{ id: null, name: '— agenda padrão —' }, ...opts.value.schedules])
const policyOptions = computed(() => [{ id: null, name: '— política global —' }, ...opts.value.policies])
const platformLabel = (p) => `${p.vendor} · ${p.name}`
const crits = [{ v: null, l: '— herdar do cliente —' }, { v: 1, l: '1 · Crítica' }, { v: 2, l: '2 · Alta' }, { v: 3, l: '3 · Média' }, { v: 4, l: '4 · Baixa' }]

// ------------------------------------------------ nova credencial sem sair do ativo
const cDialog = ref(false)
const c = ref({})
const selectedCred = computed(() => opts.value.creds.find((x) => x.id === f.value.credential_id))
const newKinds = computed(() => CRED_KINDS.filter((k) => (f.value.collection_method === 'api' ? k.value === 'api_token' : k.value !== 'api_token')))
function openCred() {
  const api = f.value.collection_method === 'api'
  c.value = { name: `${f.value.hostname || 'ativo'}-${api ? 'api' : 'ssh'}`, kind: api ? 'api_token' : 'ssh_password',
    username: '', secret: '', extra: '', description: f.value.hostname ? `Criada no cadastro de ${f.value.hostname}` : '' }
  cDialog.value = true
}
async function saveCred() {
  const body = { name: c.value.name, kind: c.value.kind, username: c.value.username || null, secret: c.value.secret,
    extra: c.value.extra || null, description: c.value.description || null }
  const r = await post('/api/credentials', body)
  opts.value.creds = [...opts.value.creds, r].sort((a, b) => a.name.localeCompare(b.name))
  f.value.credential_id = r.id
  cDialog.value = false
}

async function save() {
  busy.value = true
  try {
    const body = { ...f.value, tags: tagsText.value.split(',').map((s) => s.trim()).filter(Boolean),
      site: f.value.site || null, notes: f.value.notes || null }
    const r = props.device ? await put(`/api/devices/${props.device.id}`, body) : await post('/api/devices', body)
    emit('saved', r)
  } catch { /* toast já exibido */ } finally { busy.value = false }
}
</script>

<template>
  <div class="form">
    <div class="two">
      <div class="f"><label>Cliente *</label><Select v-model="f.customer_id" :options="opts.customers" optionLabel="name" optionValue="id" filter placeholder="Selecione" /></div>
      <div class="f"><label>Tipo de ativo *</label><Select v-model="f.device_type_id" :options="opts.types" optionLabel="name" optionValue="id" placeholder="Selecione" /></div>
    </div>
    <div class="two">
      <div class="f"><label>Hostname *</label><InputText v-model="f.hostname" placeholder="fw-dc1-borda01" /></div>
      <div class="f"><label>Endereço de gerência *</label><InputText v-model="f.mgmt_address" placeholder="10.10.0.1 ou fqdn" /></div>
    </div>
    <div class="three">
      <div class="f"><label>Plataforma *</label><Select v-model="f.platform_id" :options="opts.platforms" :optionLabel="platformLabel" optionValue="id" filter placeholder="Fabricante / SO" /></div>
      <div class="f"><label>Método</label><InputText :modelValue="f.collection_method === 'api' ? 'API REST' : 'SSH'" disabled /></div>
      <div class="f"><label>Porta</label><InputNumber v-model="f.port" :useGrouping="false" :placeholder="f.collection_method === 'api' ? '443' : '22'" /></div>
    </div>
    <div class="two">
      <div class="f"><label>Credencial *</label>
        <div class="row nowrap">
          <Select v-model="f.credential_id" :options="credOptions" optionLabel="name" optionValue="id" placeholder="Selecione" :disabled="credsDenied" filter style="flex: 1; min-width: 0">
            <template #option="{ option }"><div>{{ option.name }} <span class="small muted">{{ option.username }} · em uso por {{ option.usage_count }}</span></div></template>
          </Select>
          <GuardedButton role="admin" icon="pi pi-plus" label="Nova" severity="secondary" @click="openCred" />
        </div>
        <span class="hint" v-if="credsDenied">Seu perfil não lista credenciais (requer Analista NOC).</span>
        <span class="hint" v-else-if="selectedCred"><i :class="selectedCred.has_secret ? 'pi pi-lock ok-text' : 'pi pi-exclamation-triangle err-text'" />
          {{ selectedCred.has_secret ? `Segredo armazenado${selectedCred.username ? ' para ' + selectedCred.username : ''} (alterado em ${dt(selectedCred.secret_changed_at)})` : 'Credencial sem segredo armazenado' }}</span>
        <span class="hint" v-else-if="!credOptions.length">Nenhuma credencial do tipo {{ f.collection_method === 'api' ? 'token de API' : 'SSH' }}: use "Nova" para criar aqui mesmo.</span>
        <span class="hint" v-else>Escolha uma credencial existente ou crie uma nova; ela fica disponível para outros ativos.</span></div>
      <div class="f" v-if="f.collection_method === 'ssh'"><label>Template de comandos</label>
        <Select v-model="f.command_template_id" :options="templateOptions" optionLabel="name" optionValue="id" placeholder="— padrão da plataforma —" /></div>
      <div class="f" v-else><label>Validar certificado TLS</label><ToggleSwitch v-model="f.api_verify_tls" />
        <span class="hint">Desative para certificados autoassinados do FortiGate.</span></div>
    </div>
    <div class="three">
      <div class="f"><label>Agenda</label><Select v-model="f.schedule_id" :options="scheduleOptions" optionLabel="name" optionValue="id" placeholder="— agenda padrão —" /></div>
      <div class="f"><label>Retenção</label><Select v-model="f.retention_policy_id" :options="policyOptions" optionLabel="name" optionValue="id" placeholder="— política global —" /></div>
      <div class="f"><label>Criticidade</label><Select v-model="f.criticality" :options="crits" optionLabel="l" optionValue="v" placeholder="— herdar do cliente —" /></div>
    </div>
    <div class="two">
      <div class="f"><label>Site / Datacenter</label><InputText v-model="f.site" /></div>
      <div class="f"><label>Tags</label><InputText v-model="tagsText" placeholder="borda, bgp, legacy-ssh" />
        <span class="hint">A tag <code>legacy-ssh</code> habilita algoritmos SSH antigos (equipamentos legados).</span></div>
    </div>
    <div class="f"><label>Observações</label><Textarea v-model="f.notes" rows="2" /></div>
    <Dialog v-model:visible="cDialog" header="Nova credencial" modal :style="{ width: '560px', maxWidth: '96vw' }">
      <div class="form">
        <div class="two"><div class="f"><label>Nome *</label><InputText v-model="c.name" /></div>
          <div class="f"><label>Tipo *</label><Select v-model="c.kind" :options="newKinds" optionLabel="label" optionValue="value" /></div></div>
        <div class="f" v-if="c.kind !== 'api_token'"><label>Usuário *</label><InputText v-model="c.username" autocomplete="off" /></div>
        <div class="f" v-if="c.kind === 'ssh_key'"><label>Chave privada *</label><Textarea v-model="c.secret" rows="5" class="mono" placeholder="-----BEGIN OPENSSH PRIVATE KEY-----" /></div>
        <div class="f" v-else><label>{{ c.kind === 'api_token' ? 'Token de API *' : 'Senha *' }}</label>
          <Password v-model="c.secret" :feedback="false" toggleMask fluid autocomplete="new-password" /></div>
        <div class="f" v-if="c.kind !== 'api_token'"><label>{{ c.kind === 'ssh_key' ? 'Passphrase da chave' : 'Senha de enable' }} (opcional)</label>
          <Password v-model="c.extra" :feedback="false" toggleMask fluid autocomplete="new-password" /></div>
        <span class="hint">Cifrada com AES-256-GCM. Fica na lista de Credenciais e pode ser reutilizada em outros ativos.</span>
        <div class="row end"><Button label="Cancelar" text @click="cDialog = false" />
          <Button label="Criar e usar neste ativo" icon="pi pi-lock" @click="saveCred"
            :disabled="!c.name || !c.secret || (c.kind !== 'api_token' && !c.username)" /></div>
      </div>
    </Dialog>
    <div class="row between">
      <div class="row"><ToggleSwitch v-model="f.enabled" inputId="en" /><label for="en">Backup habilitado</label></div>
      <div class="row"><Button label="Cancelar" text @click="emit('cancel')" />
        <Button label="Salvar" icon="pi pi-check" :loading="busy" @click="save"
          :disabled="!f.customer_id || !f.device_type_id || !f.platform_id || !f.hostname || !f.mgmt_address || !f.credential_id" /></div>
    </div>
  </div>
</template>
