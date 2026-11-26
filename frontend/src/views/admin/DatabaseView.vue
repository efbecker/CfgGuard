<script setup>
import { onMounted, ref } from 'vue'
import { get, post } from '../../api'
import { dt } from '../../format'
import LiveLog from '../../components/LiveLog.vue'

const data = ref(null)
const mode = ref('remote_ssh')
const form = ref({ dbname: 'cfgguard', dbuser: 'cfgguard', host: '', ssh_port: 22, ssh_user: '', ssh_password: '', ssh_key: '',
  sudo_password: '', allow_cidr: '', db_host: '', db_port: null, dsn: '', migrate_data: true })
const lines = ref([])
const status = ref(null)
const busy = ref(false)
async function load() { data.value = await get('/api/admin/database') }
onMounted(load)
const modes = [{ value: 'local', label: 'Local' }, { value: 'remote_ssh', label: 'Servidor dedicado (SSH)' }, { value: 'existing', label: 'Banco existente' }]

async function run() {
  busy.value = true; lines.value = []; status.value = 'running'
  try {
    const r = await post('/api/admin/database/provision', { ...form.value, mode: mode.value })
    const es = new EventSource(`/api/setup/provision/${r.id}/stream`)
    es.onmessage = (ev) => lines.value.push(JSON.parse(ev.data).line)
    es.addEventListener('done', (ev) => { status.value = JSON.parse(ev.data).status; es.close(); busy.value = false; load() })
  } catch { busy.value = false; status.value = null }
}
</script>

<template>
  <div v-if="data">
    <div class="page-head"><div><h1>Banco de dados</h1><div class="sub">Conexão atual e provisionamento de um novo PostgreSQL</div></div></div>
    <div class="grid c3">
      <div class="panel">
        <h2>Conexão atual</h2>
        <dl class="kv small">
          <dt>Banco</dt><dd>{{ data.info.database }}</dd><dt>Usuário</dt><dd>{{ data.info.user }}</dd>
          <dt>Servidor</dt><dd class="mono">{{ data.info.server_addr || 'socket local' }}:{{ data.info.server_port }}</dd>
          <dt>Tamanho</dt><dd>{{ data.info.size }} (configs: {{ data.info.blobs_size }})</dd>
          <dt>Versões</dt><dd>{{ data.info.versions }} ({{ data.info.blobs }} conteúdos únicos)</dd>
        </dl>
        <p class="small muted">{{ data.info.version }}</p>
      </div>
      <div class="panel form" style="grid-column: span 2">
        <h2>Provisionar PostgreSQL</h2>
        <Message severity="warn" :closable="false">Ao concluir, a aplicação passa a usar o novo banco. Com "Copiar dados" ativo, todo o conteúdo atual
          (ativos, versões, usuários) é copiado antes da troca; se a cópia falhar, nada muda.</Message>
        <SelectButton v-model="mode" :options="modes" optionLabel="label" optionValue="value" :allowEmpty="false" :disabled="busy" />
        <template v-if="mode === 'remote_ssh'">
          <div class="three"><div class="f"><label>Servidor</label><InputText v-model="form.host" /></div>
            <div class="f"><label>Porta SSH</label><InputNumber v-model="form.ssh_port" :useGrouping="false" /></div>
            <div class="f"><label>Usuário (sudo)</label><InputText v-model="form.ssh_user" /></div></div>
          <div class="two"><div class="f"><label>Senha SSH</label><Password v-model="form.ssh_password" :feedback="false" toggleMask fluid /></div>
            <div class="f"><label>Senha do sudo (se diferente)</label><Password v-model="form.sudo_password" :feedback="false" toggleMask fluid /></div></div>
          <div class="f"><label>…ou chave privada</label><Textarea v-model="form.ssh_key" rows="3" class="mono" /></div>
          <div class="three"><div class="f"><label>Rede no pg_hba</label><InputText v-model="form.allow_cidr" placeholder="automático" /></div>
            <div class="f"><label>Host do banco</label><InputText v-model="form.db_host" placeholder="= servidor" /></div>
            <div class="f"><label>Porta</label><InputNumber v-model="form.db_port" :useGrouping="false" placeholder="detectada" /></div></div>
        </template>
        <div class="f" v-if="mode === 'existing'"><label>String de conexão</label><InputText v-model="form.dsn" class="mono" placeholder="postgresql://usuario:senha@host:5432/banco?sslmode=require" /></div>
        <div class="two" v-if="mode !== 'existing'"><div class="f"><label>Banco</label><InputText v-model="form.dbname" /></div><div class="f"><label>Usuário</label><InputText v-model="form.dbuser" /></div></div>
        <div class="row"><ToggleSwitch v-model="form.migrate_data" inputId="md" /><label for="md">Copiar dados do banco atual para o novo</label></div>
        <LiveLog v-if="lines.length" :lines="lines" height="300px" />
        <div class="row end"><Button label="Provisionar" icon="pi pi-play" :loading="busy" @click="run" /></div>
      </div>
    </div>
    <div class="panel">
      <h2>Histórico de provisionamentos</h2>
      <DataTable :value="data.runs" size="small">
        <Column header="Início"><template #body="{ data: r }">{{ dt(r.started_at) }}</template></Column>
        <Column field="mode" header="Modo" /><Column field="target_host" header="Servidor" /><Column field="pg_version" header="PostgreSQL" />
        <Column header="Status"><template #body="{ data: r }"><Tag :severity="r.status === 'success' ? 'success' : 'danger'" :value="r.status" /></template></Column>
      </DataTable>
    </div>
  </div>
</template>
