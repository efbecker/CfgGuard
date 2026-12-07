<script setup>
import { computed, onMounted, ref } from 'vue'
import { useToast } from 'primevue/usetoast'
import { useConfirm } from 'primevue/useconfirm'
import { del, get, post } from '../../api'
import { dt } from '../../format'

const toast = useToast()
const confirm = useConfirm()
const state = ref(null)
const busy = ref('')
const warnings = ref([])
const activatedUrl = ref('')

const form = ref({ domain: '' })
const files = ref({ certificate: null, private_key: null, chain: null })
const inputEls = {}
const here = window.location.host

const cert = computed(() => state.value?.certificate)
const server = computed(() => state.value?.server || {})
const canSubmit = computed(() => form.value.domain.trim() && files.value.certificate && files.value.private_key)
const otherHost = computed(() => cert.value && window.location.hostname.toLowerCase() !== cert.value.domain)

async function load() {
  state.value = await get('/api/admin/tls')
  if (!form.value.domain) form.value.domain = cert.value?.domain || ''
}
onMounted(load)

function pick(kind, ev) { files.value[kind] = ev.target.files[0] || null }

function b64(file) {
  return new Promise((resolve, reject) => {
    const r = new FileReader()
    r.onload = () => resolve(String(r.result).split(',', 2)[1] || '')
    r.onerror = () => reject(r.error)
    r.readAsDataURL(file)
  })
}

function clearFiles() {
  files.value = { certificate: null, private_key: null, chain: null }
  for (const el of Object.values(inputEls)) if (el) el.value = ''
}

async function activate() {
  busy.value = 'upload'
  warnings.value = []
  activatedUrl.value = ''
  try {
    const body = {
      domain: form.value.domain.trim(),
      certificate: await b64(files.value.certificate),
      private_key: await b64(files.value.private_key),
      chain: files.value.chain ? await b64(files.value.chain) : null,
    }
    const r = await post('/api/admin/tls', body)
    state.value = r
    warnings.value = r.warnings || []
    activatedUrl.value = r.url
    clearFiles()
    toast.add({ severity: 'success', summary: 'HTTPS ativo', detail: r.url, life: 5000 })
  } finally { busy.value = '' }
}

async function reapply() {
  busy.value = 'reapply'
  try {
    state.value = await post('/api/admin/tls/reapply')
    toast.add({ severity: 'success', summary: 'Certificado aplicado novamente', life: 3000 })
  } catch { await load() } finally { busy.value = '' }
}

function remove() {
  confirm.require({
    header: 'Remover certificado',
    message: `Remover o certificado de ${cert.value.domain} e voltar ao certificado autoassinado? Os navegadores vão voltar a mostrar alerta de segurança.`,
    acceptProps: { label: 'Remover', severity: 'danger' }, rejectProps: { label: 'Cancelar', text: true },
    accept: async () => {
      busy.value = 'remove'
      try {
        state.value = await del('/api/admin/tls')
        toast.add({ severity: 'success', summary: 'Certificado removido', detail: 'Voltou ao autoassinado', life: 4000 })
      } finally { busy.value = '' }
    },
  })
}

function statusTag(c) {
  if (c.expired) return { severity: 'danger', value: 'Vencido' }
  if (c.apply_status === 'failed') return { severity: 'danger', value: 'Falha ao aplicar' }
  if (!c.in_use) return { severity: 'warn', value: 'Não aplicado' }
  if (c.days_left < 30) return { severity: 'warn', value: `Vence em ${c.days_left} dias` }
  return { severity: 'success', value: 'HTTPS ativo' }
}
const date = (v) => v ? new Date(v).toLocaleDateString('pt-BR') : '—'
</script>

<template>
  <div v-if="state">
    <div class="page-head"><div><h1>Domínio &amp; HTTPS</h1>
      <div class="sub">Envie o certificado do domínio e a chave privada. O CfgGuard valida os arquivos, ativa o HTTPS na
        porta 443 e redireciona todo acesso HTTP para o domínio. O certificado fica gravado no banco e volta
        sozinho numa reinstalação que use o mesmo banco.</div></div></div>

    <div class="panel">
      <h2><i class="pi pi-lock" /> Certificado em uso</h2>
      <div v-if="cert" class="cert-card">
        <div class="row">
          <i class="pi pi-verified" :class="statusTag(cert).severity === 'success' ? 'ok' : 'bad'" />
          <span class="mono url">https://{{ cert.domain }}</span>
          <Tag :severity="statusTag(cert).severity" :value="statusTag(cert).value" />
        </div>
        <div class="meta">
          <div><span>Emitido por:</span> {{ cert.issuer_cn || '—' }}</div>
          <div><span>Validade:</span> {{ date(cert.not_before) }} a {{ date(cert.not_after) }}
            <span class="muted">({{ cert.expired ? 'vencido' : `${cert.days_left} dias restantes` }})</span></div>
          <div><span>Nomes cobertos:</span> <span class="mono">{{ cert.sans.join(', ') }}</span></div>
          <div><span>Enviado por</span> {{ cert.uploaded_by || '—' }} em {{ dt(cert.uploaded_at) }}</div>
          <div><span>Cadeia:</span> {{ cert.chain_count }} certificado(s)</div>
          <div><span>Aplicado em:</span> {{ dt(cert.applied_at) }}</div>
        </div>
        <div class="fp mono">SHA-256 {{ cert.fingerprint }}</div>
        <Message v-if="cert.apply_status === 'failed' && cert.apply_message" severity="error" :closable="false">{{ cert.apply_message }}</Message>
        <Message v-else-if="!cert.in_use" severity="warn" :closable="false">O servidor não está usando este certificado
          agora. Use <b>Aplicar novamente</b>.</Message>
        <Message v-if="otherHost && cert.in_use" severity="info" :closable="false">Você está acessando por
          <code>{{ here }}</code>. O endereço oficial é <a :href="`https://${cert.domain}/admin/https`">https://{{ cert.domain }}</a>.</Message>
        <div class="row">
          <Button label="Aplicar novamente" icon="pi pi-refresh" severity="secondary" :loading="busy === 'reapply'" :disabled="!!busy" @click="reapply" />
          <Button label="Remover e voltar ao autoassinado" icon="pi pi-trash" text severity="secondary" :loading="busy === 'remove'" :disabled="!!busy" @click="remove" />
        </div>
      </div>
      <div v-else class="empty">
        <Tag severity="warn" value="Autoassinado" />
        <span>Nenhum certificado de domínio enviado. O servidor usa um certificado autoassinado
          <template v-if="server.domain">(<span class="mono">{{ server.domain }}</span>)</template>, e os navegadores mostram alerta de segurança.</span>
      </div>
    </div>

    <div class="panel form">
      <h2>{{ cert ? 'Trocar certificado' : 'Enviar certificado' }}</h2>
      <div class="f"><label>Domínio</label>
        <InputText v-model="form.domain" class="mono" placeholder="cfgguard.empresa.com.br" />
        <span class="hint">O DNS do domínio precisa apontar para este servidor e a porta 443 precisa estar liberada.</span></div>
      <div class="three">
        <div class="f"><label>Certificado</label>
          <input :ref="(el) => (inputEls.certificate = el)" type="file" accept=".pem,.crt,.cer,.der" class="file-input" @change="pick('certificate', $event)" />
          <span class="hint">PEM ou CRT. Pode ser o fullchain (certificado + intermediários).</span></div>
        <div class="f"><label>Chave privada</label>
          <input :ref="(el) => (inputEls.private_key = el)" type="file" accept=".pem,.key" class="file-input" @change="pick('private_key', $event)" />
          <span class="hint">PEM/KEY sem senha.</span></div>
        <div class="f"><label>Cadeia intermediária (opcional)</label>
          <input :ref="(el) => (inputEls.chain = el)" type="file" accept=".pem,.crt,.cer,.ca-bundle" class="file-input" @change="pick('chain', $event)" />
          <span class="hint">Só se o certificado acima não incluir os intermediários.</span></div>
      </div>
      <div class="row">
        <Button label="Validar e ativar HTTPS" icon="pi pi-upload" :disabled="!canSubmit || !!busy" :loading="busy === 'upload'" @click="activate" />
      </div>
      <Message v-if="activatedUrl" severity="success" :closable="false">HTTPS ativo. Acesse por
        <a :href="activatedUrl">{{ activatedUrl }}</a>.</Message>
      <Message v-for="w in warnings" :key="w" severity="warn" :closable="false">{{ w }}</Message>
      <span class="hint">A chave privada fica cifrada no banco com a chave mestra (<code>/etc/cfgguard/master.key</code>).
        Numa reinstalação em outro servidor, copie a chave mestra junto com o banco ou envie o certificado de novo.</span>
    </div>
  </div>
</template>

<style scoped>
.cert-card { border: 1px solid var(--cg-border); border-radius: 10px; padding: 16px; display: grid; gap: 12px; }
.url { font-size: 1.05rem; font-weight: 600; }
.pi-verified.ok { color: var(--p-green-500); }
.pi-verified.bad { color: var(--p-orange-500); }
.meta { display: grid; grid-template-columns: 1fr 1fr; gap: 6px 24px; font-size: .9rem; }
.meta span:first-child, .muted { color: var(--cg-muted); }
.fp { font-size: .72rem; color: var(--cg-muted); word-break: break-all; }
.empty { display: flex; gap: 12px; align-items: center; color: var(--cg-muted); text-align: left; padding: 8px 0; }
.file-input { padding: 6px 0; color: var(--cg-text); max-width: 100%; }
.form .hint { font-size: .78rem; color: var(--cg-muted); }
@media (max-width: 1100px) { .meta { grid-template-columns: 1fr; } .form .three { grid-template-columns: 1fr; } }
</style>
