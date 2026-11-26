<script setup>
import { computed, onBeforeUnmount, ref } from 'vue'
import { useToast } from 'primevue/usetoast'
import { useConfirm } from 'primevue/useconfirm'
import { api, ApiError, del, get, post, put } from '../../api'
import { bytes, dt, JOB_STATUS } from '../../format'
import { useLive } from '../../live'

const toast = useToast()
const confirm = useConfirm()
const data = ref(null)
const cfg = ref(null)
const saving = ref(false)

const WEEKDAYS = ['Domingo', 'Segunda', 'Terça', 'Quarta', 'Quinta', 'Sexta', 'Sábado'].map((l, v) => ({ l, v }))
const ORIGIN = { scheduled: 'Agendado', manual: 'Manual', safety: 'Segurança', upload: 'Enviado' }
const freqOptions = computed(() => Object.entries(data.value?.frequencies || {}).map(([v, l]) => ({ v, l })))

async function load() {
  data.value = await get('/api/admin/db-backups')
  if (!cfg.value) {
    const s = data.value.settings
    cfg.value = { enabled: s.enabled !== false, frequency: s.frequency || 'daily', time: s.time || '01:15',
      weekday: s.weekday ?? 0, keep_count: s.keep_count ?? 14, password: '', clear_password: false }
  }
  if (data.value.restore?.running && !restoring.value) watchRestore()
}
useLive(load, { debounceMs: 1500, intervalS: 20 })

async function saveSchedule() {
  saving.value = true
  try {
    const body = { ...cfg.value, password: cfg.value.password || null }
    await put('/api/admin/db-backups/schedule', body)
    toast.add({ severity: 'success', summary: 'Agendamento salvo', life: 2500 })
    cfg.value.password = ''
    cfg.value.clear_password = false
    load()
  } finally { saving.value = false }
}
async function runNow() {
  const r = await post('/api/admin/db-backups/run')
  toast.add({ severity: 'info', summary: 'Backup do banco iniciado', detail: `Execução #${r.job_id}. O histórico atualiza sozinho.`, life: 4000 })
}
function remove(b) {
  confirm.require({ header: 'Excluir backup', message: `Excluir o arquivo ${b.file_name}? Isso não pode ser desfeito.`,
    acceptProps: { label: 'Excluir', severity: 'danger' }, rejectProps: { label: 'Cancelar', text: true },
    accept: async () => { await del(`/api/admin/db-backups/${b.id}`); load() } })
}

// ---------------------------------------------------------------- upload
const file = ref(null)
const uploadPassword = ref('')
const uploading = ref(false)
function pick(e) { file.value = e.target.files?.[0] || null }
function cookie(n) { const m = document.cookie.match(new RegExp('(?:^|; )' + n + '=([^;]*)')); return m ? decodeURIComponent(m[1]) : '' }
async function upload() {
  uploading.value = true
  try {
    const res = await fetch('/api/admin/db-backups/upload', {
      method: 'PUT', credentials: 'same-origin', body: file.value,
      headers: { 'Content-Type': 'application/octet-stream', 'X-CSRF-Token': cookie('cfgguard_csrf'),
        'X-Filename': encodeURIComponent(file.value.name), 'X-Backup-Password': encodeURIComponent(uploadPassword.value) },
    })
    const body = await res.json().catch(() => ({}))
    if (!res.ok) throw new ApiError(res.status, body.detail)
    toast.add({ severity: 'success', summary: 'Arquivo enviado e verificado', detail: `${body.objects} objetos`, life: 3000 })
    await load()
    const b = data.value.items.find((x) => x.id === body.id)
    if (b) openRestore(b, uploadPassword.value)
    file.value = null
    uploadPassword.value = ''
  } catch (e) {
    toast.add({ severity: 'error', summary: 'Falha no envio', detail: e.message, life: 7000 })
  } finally { uploading.value = false }
}

// ---------------------------------------------------------------- restauração
const rDialog = ref(false)
const rTarget = ref(null)
const rPassword = ref('')
const rConfirm = ref('')
const restoring = ref(false)
const restoreState = ref(null)
let poll = null
function openRestore(b, pw = '') {
  rTarget.value = b
  rPassword.value = pw
  rConfirm.value = ''
  rDialog.value = true
}
async function doRestore() {
  await post(`/api/admin/db-backups/${rTarget.value.id}/restore`, { confirm: rConfirm.value, password: rPassword.value || null })
  rDialog.value = false
  watchRestore()
}
function watchRestore() {
  restoring.value = true
  clearInterval(poll)
  poll = setInterval(async () => {
    try {
      restoreState.value = await api('/api/admin/db-backups/restore-status', { quiet: true })
    } catch (e) {
      if (e.status === 401) { clearInterval(poll); location.href = '/login'; return }
      return
    }
    if (!restoreState.value.running) {
      clearInterval(poll)
      restoring.value = false
      const ok = restoreState.value.status === 'success'
      toast.add({ severity: ok ? 'success' : 'error', summary: ok ? 'Banco restaurado' : 'Restauração falhou',
        detail: ok ? 'Recarregando os dados…' : 'Veja o registro abaixo. O banco não foi alterado.', life: 6000 })
      load()
    }
  }, 1500)
}
onBeforeUnmount(() => clearInterval(poll))

const labels = computed(() => data.value?.stat_labels || {})
function summary(c) {
  if (!c?.counts) return ''
  const k = c.counts
  return `${k.devices ?? 0} ativos · ${k.customers ?? 0} clientes · ${k.credentials ?? 0} credenciais · ${k.config_versions ?? 0} versões`
}
const canAct = (b) => b.status === 'success' && !b.deleted_at
</script>

<template>
  <div v-if="data && cfg">
    <div class="page-head">
      <div><h1>Backup do banco de dados</h1>
        <div class="sub">pg_dump (formato custom, compactado) em <code>{{ data.directory }}</code> · {{ bytes(data.total_bytes) }} em disco</div></div>
    </div>
    <Message severity="warn" :closable="false">A chave mestra <code>/etc/cfgguard/master.key</code> não vai no backup (por segurança). Guarde uma cópia dela em local seguro: sem ela as credenciais de um backup restaurado em outro servidor não podem ser decifradas.</Message>

    <div v-if="restoring || (restoreState && restoreState.log.length)" class="panel" style="margin-top: 16px">
      <h2><i :class="restoring ? 'pi pi-spin pi-spinner' : (restoreState?.status === 'success' ? 'pi pi-check-circle ok-text' : 'pi pi-times-circle err-text')" />
        {{ restoring ? 'Restaurando o banco…' : (restoreState?.status === 'success' ? 'Restauração concluída' : 'Restauração falhou') }}</h2>
      <pre class="mono small restore-log">{{ (restoreState?.log || ['Iniciando…']).join('\n') }}</pre>
      <Button v-if="!restoring" label="Fechar" text size="small" @click="restoreState = null" />
    </div>

    <div class="grid c2" style="margin-top: 16px">
      <div class="panel form">
        <h2><i class="pi pi-calendar" /> Agendamento automático</h2>
        <div class="row"><Checkbox v-model="cfg.enabled" binary inputId="dbe" /><label for="dbe"><b>Backup automático ativado</b></label></div>
        <div class="two">
          <div class="f"><label>Frequência</label><Select v-model="cfg.frequency" :options="freqOptions" optionLabel="l" optionValue="v" :disabled="!cfg.enabled" /></div>
          <div class="f"><label>{{ cfg.frequency === 'hourly' ? 'Minuto' : 'Horário' }} ({{ data.settings.timezone }})</label>
            <InputText v-model="cfg.time" type="time" :disabled="!cfg.enabled" /></div>
        </div>
        <div class="two">
          <div class="f" v-if="cfg.frequency === 'weekly'"><label>Dia da semana</label><Select v-model="cfg.weekday" :options="WEEKDAYS" optionLabel="l" optionValue="v" :disabled="!cfg.enabled" /></div>
          <div class="f"><label>Reter últimos (nº de backups)</label><InputNumber v-model="cfg.keep_count" :min="1" :max="1000" showButtons /></div>
        </div>
        <div class="f"><label>Senha do backup (proteção AES-256, opcional)</label>
          <Password v-model="cfg.password" :feedback="false" toggleMask fluid autocomplete="new-password"
            :placeholder="data.settings.has_password ? '•••••••• (configurada; digite só para trocar)' : 'sem senha: arquivo não cifrado'" />
          <span class="hint" v-if="data.settings.has_password && !cfg.clear_password"><i class="pi pi-lock ok-text" /> Os novos backups são cifrados.
            <a href="#" @click.prevent="cfg.clear_password = true; cfg.password = ''">Remover senha</a></span>
          <span class="hint err-text" v-else-if="cfg.clear_password">A senha será removida ao salvar. <a href="#" @click.prevent="cfg.clear_password = false">Desfazer</a></span>
          <span class="hint" v-else>Mínimo 8 caracteres. Sem a senha não é possível restaurar o arquivo, então guarde-a junto da master.key.</span>
        </div>
        <div class="row">
          <Button label="Salvar agendamento" icon="pi pi-save" @click="saveSchedule" :loading="saving" />
          <Button label="Rodar backup agora" icon="pi pi-play" severity="secondary" @click="runNow" :disabled="restoring" />
        </div>
        <div class="small muted"><i class="pi pi-clock" /> Próximo backup: <b>{{ data.next_run_at ? dt(data.next_run_at) : 'desativado' }}</b></div>
      </div>

      <div class="panel">
        <h2><i class="pi pi-database" /> Conteúdo do banco agora</h2>
        <div class="small muted" style="margin-bottom: 8px">Contagem direta no PostgreSQL ({{ data.stats.database }}, versão {{ data.stats.server_version }}, {{ bytes(data.stats.db_size) }}). Use para conferir que o que foi cadastrado está gravado.</div>
        <div class="stat-grid">
          <div v-for="(label, key) in labels" :key="key" class="stat"><div class="n">{{ data.stats.counts[key] }}</div><div class="l">{{ label }}</div></div>
        </div>
        <div class="small muted" style="margin-top: 8px">Última versão de configuração gravada: {{ data.stats.last_version_at ? dt(data.stats.last_version_at) : 'nenhuma' }} · último registro de auditoria: {{ dt(data.stats.last_audit_at) }}</div>
      </div>
    </div>

    <div class="panel form" style="margin-top: 16px">
      <h2><i class="pi pi-upload" /> Restaurar de um arquivo enviado</h2>
      <Message severity="error" :closable="false" size="small">A restauração substitui <b>todos</b> os dados atuais (ativos, credenciais, versões, usuários). Antes de restaurar o CfgGuard gera automaticamente um backup de segurança do estado atual, e se o pg_restore falhar nada é alterado.</Message>
      <div class="two">
        <div class="f"><label>Arquivo de backup (.dump ou .dump.enc)</label><input type="file" accept=".dump,.enc,.backup" @change="pick" class="file-input" /></div>
        <div class="f"><label>Senha do backup (se o arquivo for cifrado)</label><Password v-model="uploadPassword" :feedback="false" toggleMask fluid autocomplete="new-password" /></div>
      </div>
      <div class="row"><Button label="Enviar e restaurar…" icon="pi pi-replay" severity="danger" :disabled="!file || restoring" :loading="uploading" @click="upload" />
        <span class="small muted">O arquivo é verificado antes; a confirmação vem em seguida.</span></div>
    </div>

    <div class="panel" style="margin-top: 16px">
      <div class="row" style="justify-content: space-between"><h2><i class="pi pi-history" /> Histórico</h2>
        <Button label="Atualizar lista" icon="pi pi-refresh" text size="small" @click="load" /></div>
      <DataTable :value="data.items" size="small" paginator :rows="15" :rowClass="(b) => (b.deleted_at ? 'row-dim' : '')">
        <Column header="Data/hora"><template #body="{ data: b }">{{ dt(b.started_at) }}
          <div v-if="b.restored_at" class="small"><Tag severity="info" value="restaurado" /> {{ dt(b.restored_at) }}</div></template></Column>
        <Column header="Tipo"><template #body="{ data: b }">{{ ORIGIN[b.origin] || b.origin }} <i v-if="b.encrypted" class="pi pi-lock small" v-tooltip="'Cifrado com senha (AES-256)'" /></template></Column>
        <Column header="Origem"><template #body="{ data: b }">{{ b.requested_by || 'sistema' }}</template></Column>
        <Column header="Status"><template #body="{ data: b }"><Tag :severity="b.deleted_at ? 'secondary' : JOB_STATUS[b.status]?.severity"
          :value="b.deleted_at ? 'Removido' : (b.status === 'success' ? 'OK' : JOB_STATUS[b.status]?.label)" /></template></Column>
        <Column header="Tamanho"><template #body="{ data: b }">{{ bytes(b.size_bytes) }}</template></Column>
        <Column header="Mensagem"><template #body="{ data: b }">
          <div class="small">{{ b.error_message || b.message }}</div>
          <div class="small muted">{{ summary(b.contents) }}</div>
          <div class="mono small muted">{{ b.file_name }}</div></template></Column>
        <Column style="width: 130px"><template #body="{ data: b }">
          <a v-if="canAct(b)" :href="`/api/admin/db-backups/${b.id}/download`"><Button icon="pi pi-download" text size="small" v-tooltip="'Baixar'" /></a>
          <Button v-if="canAct(b)" icon="pi pi-replay" text size="small" severity="warn" v-tooltip="'Restaurar'" :disabled="restoring" @click="openRestore(b)" />
          <Button icon="pi pi-trash" text size="small" severity="danger" v-tooltip="'Excluir'" :disabled="b.status === 'running'" @click="remove(b)" /></template></Column>
      </DataTable>
    </div>

    <Dialog v-model:visible="rDialog" header="Restaurar banco de dados" modal :style="{ width: '640px', maxWidth: '96vw' }">
      <div class="form" v-if="rTarget">
        <div>Backup de <b>{{ dt(rTarget.started_at) }}</b> ({{ ORIGIN[rTarget.origin] }}, {{ bytes(rTarget.size_bytes) }})<div class="mono small muted">{{ rTarget.file_name }}</div></div>
        <table v-if="rTarget.contents" class="cmp small">
          <thead><tr><th></th><th>Agora</th><th>No backup</th></tr></thead>
          <tbody><tr v-for="(label, key) in labels" :key="key"><td>{{ label }}</td><td>{{ data.stats.counts[key] }}</td>
            <td :class="{ diff: rTarget.contents.counts[key] !== data.stats.counts[key] }">{{ rTarget.contents.counts[key] ?? '–' }}</td></tr></tbody>
        </table>
        <Message severity="error" :closable="false" size="small">Todos os dados atuais serão substituídos pelo conteúdo deste backup. Um backup de segurança do estado atual é feito antes. Execuções em andamento serão canceladas e os workers reiniciados.</Message>
        <div class="f" v-if="rTarget.encrypted"><label>Senha do backup</label>
          <Password v-model="rPassword" :feedback="false" toggleMask fluid autocomplete="new-password" placeholder="vazio = usar a senha configurada" /></div>
        <div class="f"><label>Digite <b>RESTAURAR</b> para confirmar</label><InputText v-model="rConfirm" class="mono" /></div>
        <div class="row end"><Button label="Cancelar" text @click="rDialog = false" />
          <Button label="Restaurar agora" icon="pi pi-replay" severity="danger" :disabled="rConfirm.trim().toUpperCase() !== 'RESTAURAR'" @click="doRestore" /></div>
      </div>
    </Dialog>
  </div>
</template>

<style scoped>
.stat-grid { display: grid; grid-template-columns: repeat(5, 1fr); gap: 8px; }
.stat { border: 1px solid var(--cg-border); border-radius: 8px; padding: 8px 10px; }
.stat .n { font-size: 1.35rem; font-weight: 700; }
.stat .l { font-size: .78rem; color: var(--cg-muted); }
.restore-log { background: var(--cg-bg); border: 1px solid var(--cg-border); border-radius: 6px; padding: 8px; max-height: 260px; overflow: auto; white-space: pre-wrap; }
.file-input { padding: 6px 0; color: var(--cg-text); }
.cmp { width: 100%; border-collapse: collapse; }
.cmp th, .cmp td { text-align: left; padding: 3px 6px; border-bottom: 1px solid var(--cg-border); }
.cmp td.diff { color: var(--cg-stale); font-weight: 600; }
:deep(.row-dim) { opacity: .5; }
@media (max-width: 1100px) { .stat-grid { grid-template-columns: repeat(3, 1fr); } }
</style>
