<script setup>
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { get, post } from '../api'
import LiveLog from '../components/LiveLog.vue'

const router = useRouter()
const step = ref(1)
const status = ref(null)
const token = ref(new URLSearchParams(location.search).get('token') || '')
const tokenError = ref('')
const mode = ref('local')
const form = ref({ dbname: 'cfgguard', dbuser: 'cfgguard', host: '', ssh_port: 22, ssh_user: '', ssh_password: '',
  ssh_key: '', sudo_password: '', allow_cidr: '', db_host: '', db_port: null, dsn: '' })
const lines = ref([])
const runStatus = ref(null)
const busy = ref(false)
const admin = ref({ username: 'admin', password: '', password2: '', display_name: '' })
const adminError = ref('')

const modes = [
  { value: 'local', label: 'Local (este servidor)', icon: 'pi pi-server' },
  { value: 'remote_ssh', label: 'Servidor dedicado via SSH', icon: 'pi pi-cloud' },
  { value: 'existing', label: 'Banco já existente', icon: 'pi pi-link' },
]

onMounted(async () => {
  status.value = await get('/api/setup/status')
  if (!status.value.needs_admin) router.replace('/login')
  if (status.value.db_connected) step.value = token.value ? 3 : 1
})

async function verify() {
  tokenError.value = ''
  try {
    await post('/api/setup/verify-token', { token: token.value.trim() }, { quiet: true })
    step.value = status.value.db_connected ? 3 : 2
  } catch (e) { tokenError.value = e.message }
}

async function provision() {
  busy.value = true
  lines.value = []
  runStatus.value = 'running'
  try {
    const body = { ...form.value, mode: mode.value, token: token.value.trim() }
    const run = await post('/api/setup/provision', body)
    const es = new EventSource(`/api/setup/provision/${run.id}/stream?token=${encodeURIComponent(token.value.trim())}`)
    es.onmessage = (ev) => lines.value.push(JSON.parse(ev.data).line)
    es.addEventListener('done', (ev) => {
      runStatus.value = JSON.parse(ev.data).status
      es.close()
      busy.value = false
    })
    es.onerror = () => { if (runStatus.value === 'running') lines.value.push('… reconectando ao log') }
  } catch (e) {
    busy.value = false
    runStatus.value = null
  }
}

async function waitDb() {
  for (let i = 0; i < 30; i++) {
    const st = await get('/api/setup/status')
    if (st.db_connected) return true
    await new Promise((r) => setTimeout(r, 1000))
  }
  return false
}

async function next() {
  if (await waitDb()) step.value = 3
}

const adminOk = computed(() => admin.value.username && admin.value.password.length >= 10 && admin.value.password === admin.value.password2)

async function createAdmin() {
  adminError.value = ''
  try {
    await post('/api/setup/admin', { token: token.value.trim(), username: admin.value.username,
      password: admin.value.password, display_name: admin.value.display_name || null }, { quiet: true })
    location.href = '/'
  } catch (e) { adminError.value = e.message }
}
</script>

<template>
  <div class="setup">
    <div class="box">
      <div class="logo"><img src="/favicon.svg" alt="" /><div><b>Configuração inicial do CfgGuard</b>
        <span>versão {{ status?.version }}</span></div></div>
      <ol class="steps">
        <li :class="{ on: step === 1, done: step > 1 }">Token de instalação</li>
        <li :class="{ on: step === 2, done: step > 2 }">Banco de dados PostgreSQL</li>
        <li :class="{ on: step === 3 }">Administrador</li>
      </ol>

      <section v-if="step === 1" class="form">
        <p>Informe o token exibido ao final do <code>install.sh</code> (também em <code>/etc/cfgguard/setup.token</code>).</p>
        <div class="f"><label>Token de setup</label><InputText v-model="token" class="mono" @keyup.enter="verify" autofocus /></div>
        <Message v-if="tokenError" severity="error" :closable="false">{{ tokenError }}</Message>
        <div class="row end"><Button label="Continuar" icon="pi pi-arrow-right" iconPos="right" :disabled="!token" @click="verify" /></div>
      </section>

      <section v-if="step === 2" class="form">
        <SelectButton v-model="mode" :options="modes" optionLabel="label" optionValue="value" :allowEmpty="false" :disabled="busy">
          <template #option="{ option }"><i :class="option.icon" /> {{ option.label }}</template>
        </SelectButton>
        <Message v-if="mode === 'local'" severity="info" :closable="false">
          Instala o PostgreSQL do Debian neste servidor, aplica configuração otimizada (compressão lz4, scram-sha-256),
          cria usuário e banco dedicados com senha aleatória e escuta apenas em localhost.
        </Message>
        <template v-if="mode === 'remote_ssh'">
          <Message severity="info" :closable="false">
            O CfgGuard conecta via SSH (usuário com sudo), instala e configura o PostgreSQL, libera no <code>pg_hba.conf</code>
            somente o IP desta aplicação com <code>hostssl</code> e valida a conexão. As credenciais SSH não são armazenadas.
          </Message>
          <div class="three">
            <div class="f"><label>Servidor (IP/DNS)</label><InputText v-model="form.host" placeholder="10.0.0.20" /></div>
            <div class="f"><label>Porta SSH</label><InputNumber v-model="form.ssh_port" :useGrouping="false" /></div>
            <div class="f"><label>Usuário SSH</label><InputText v-model="form.ssh_user" placeholder="debian" /></div>
          </div>
          <div class="two">
            <div class="f"><label>Senha SSH</label><Password v-model="form.ssh_password" :feedback="false" toggleMask fluid /></div>
            <div class="f"><label>Senha do sudo <span class="hint">(se diferente)</span></label><Password v-model="form.sudo_password" :feedback="false" toggleMask fluid /></div>
          </div>
          <div class="f"><label>…ou chave privada SSH (PEM/OpenSSH)</label><Textarea v-model="form.ssh_key" rows="3" class="mono" placeholder="-----BEGIN OPENSSH PRIVATE KEY-----" /></div>
          <div class="three">
            <div class="f"><label>Rede liberada no pg_hba</label><InputText v-model="form.allow_cidr" placeholder="automático (IP da aplicação)" /></div>
            <div class="f"><label>Host do banco p/ a aplicação</label><InputText v-model="form.db_host" placeholder="= servidor" /></div>
            <div class="f"><label>Porta PostgreSQL</label><InputNumber v-model="form.db_port" :useGrouping="false" placeholder="detectada" /></div>
          </div>
        </template>
        <template v-if="mode === 'existing'">
          <div class="f"><label>String de conexão</label>
            <InputText v-model="form.dsn" class="mono" placeholder="postgresql://cfgguard:senha@10.0.0.20:5432/cfgguard?sslmode=require" />
            <span class="hint">O usuário precisa ser dono do banco (para criar tabelas e a extensão citext).</span></div>
        </template>
        <div v-if="mode !== 'existing'" class="two">
          <div class="f"><label>Nome do banco</label><InputText v-model="form.dbname" /></div>
          <div class="f"><label>Usuário do banco</label><InputText v-model="form.dbuser" /></div>
        </div>
        <LiveLog v-if="lines.length || busy" :lines="lines" />
        <Message v-if="runStatus === 'failed'" severity="error" :closable="false">O provisionamento falhou. Corrija o problema indicado no log e execute novamente (os passos são idempotentes).</Message>
        <div class="row end">
          <Button v-if="runStatus !== 'success'" :label="busy ? 'Provisionando…' : 'Provisionar banco'" icon="pi pi-play" :loading="busy" @click="provision" />
          <Button v-else label="Continuar" icon="pi pi-arrow-right" iconPos="right" @click="next" />
        </div>
      </section>

      <section v-if="step === 3" class="form">
        <p>Crie o primeiro administrador local. Ele continua funcionando mesmo se o AD estiver indisponível (conta de emergência).</p>
        <div class="two">
          <div class="f"><label>Usuário</label><InputText v-model="admin.username" /></div>
          <div class="f"><label>Nome de exibição</label><InputText v-model="admin.display_name" /></div>
        </div>
        <div class="two">
          <div class="f"><label>Senha (mín. 10)</label><Password v-model="admin.password" toggleMask fluid /></div>
          <div class="f"><label>Confirmar senha</label><Password v-model="admin.password2" :feedback="false" toggleMask fluid /></div>
        </div>
        <Message v-if="adminError" severity="error" :closable="false">{{ adminError }}</Message>
        <div class="row end"><Button label="Concluir instalação" icon="pi pi-check" :disabled="!adminOk" @click="createAdmin" /></div>
      </section>
    </div>
  </div>
</template>

<style scoped>
.setup { min-height: 100vh; display: grid; place-items: start center; padding: 40px 16px; background: var(--cg-bg); }
.box { width: 100%; max-width: 860px; background: var(--cg-panel); border: 1px solid var(--cg-border); border-radius: 14px; padding: 28px; }
.logo { display: flex; gap: 12px; align-items: center; margin-bottom: 18px; }
.logo img { width: 40px; } .logo b { display: block; font-size: 1.25rem; } .logo span { color: var(--cg-muted); font-size: .85rem; }
.steps { display: flex; gap: 8px; list-style: none; padding: 0; margin: 0 0 22px; counter-reset: s; flex-wrap: wrap; }
.steps li { counter-increment: s; flex: 1; padding: 10px 12px; border-radius: 8px; border: 1px solid var(--cg-border); color: var(--cg-muted); font-size: .9rem; min-width: 160px; }
.steps li::before { content: counter(s) '. '; font-weight: 700; }
.steps li.on { border-color: var(--p-primary-color); color: var(--cg-text); }
.steps li.done { color: var(--cg-ok); }
</style>
