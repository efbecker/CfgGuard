<script setup>
import { onMounted, ref } from 'vue'
import { useConfirm } from 'primevue/useconfirm'
import { useToast } from 'primevue/usetoast'
import { del, get, post, put } from '../../api'
import { CRED_KINDS, dt } from '../../format'

const confirm = useConfirm()
const toast = useToast()
const rows = ref([])
const dialog = ref(false)
const f = ref({})
async function load() { rows.value = await get('/api/credentials') }
onMounted(load)
function open(c) {
  f.value = c ? { ...c, secret: '', extra: undefined } : { name: '', kind: 'ssh_password', username: '', secret: '', extra: '', description: '' }
  dialog.value = true
}
async function save() {
  const body = { name: f.value.name, kind: f.value.kind, username: f.value.username || null, description: f.value.description || null,
    secret: f.value.secret || null }
  if (f.value.extra !== undefined) body.extra = f.value.extra
  if (f.value.id) await put(`/api/credentials/${f.value.id}`, body)
  else await post('/api/credentials', body)
  toast.add({ severity: 'success', summary: 'Credencial salva', detail: body.secret ? 'Segredo cifrado e armazenado' : 'Segredo mantido', life: 3000 })
  dialog.value = false
  load()
}
function remove(c) {
  confirm.require({ header: 'Excluir credencial', message: `Excluir ${c.name}?`, acceptProps: { label: 'Excluir', severity: 'danger' },
    rejectProps: { label: 'Cancelar', text: true }, accept: async () => { await del(`/api/credentials/${c.id}`); load() } })
}
const kindLabel = (k) => CRED_KINDS.find((x) => x.value === k)?.label || k
</script>

<template>
  <div>
    <div class="page-head">
      <div><h1>Credenciais</h1><div class="sub">Senhas, chaves e tokens são cifrados com AES-256-GCM e nunca retornam ao navegador.</div></div>
      <GuardedButton role="admin" label="Nova credencial" icon="pi pi-plus" @click="open(null)" />
    </div>
    <div class="panel">
      <DataTable :value="rows" size="small">
        <Column field="name" header="Nome"><template #body="{ data }"><b>{{ data.name }}</b><div class="small muted">{{ data.description }}</div></template></Column>
        <Column header="Tipo"><template #body="{ data }">{{ kindLabel(data.kind) }}</template></Column>
        <Column field="username" header="Usuário" />
        <Column header="Segredo"><template #body="{ data }">
          <span v-if="data.has_secret" class="small" v-tooltip="'Cifrado com AES-256-GCM. Alterado em ' + dt(data.secret_changed_at)"><i class="pi pi-lock ok-text" /> armazenado</span>
          <span v-else class="small err-text"><i class="pi pi-exclamation-triangle" /> vazio</span></template></Column>
        <Column header="Extra"><template #body="{ data }"><i v-if="data.has_extra" class="pi pi-check" v-tooltip="'Possui senha de enable/passphrase'" /></template></Column>
        <Column field="usage_count" header="Em uso" />
        <Column header="Atualizada"><template #body="{ data }"><span class="small">{{ dt(data.updated_at) }}</span></template></Column>
        <Column style="width: 110px"><template #body="{ data }">
          <GuardedButton role="admin" icon="pi pi-pencil" text size="small" @click="open(data)" />
          <GuardedButton role="admin" icon="pi pi-trash" text size="small" severity="danger" @click="remove(data)" :disabled="data.usage_count > 0" /></template></Column>
      </DataTable>
    </div>
    <Dialog v-model:visible="dialog" :header="f.id ? 'Editar credencial' : 'Nova credencial'" modal :style="{ width: '600px', maxWidth: '96vw' }">
      <div class="form">
        <div class="two"><div class="f"><label>Nome *</label><InputText v-model="f.name" placeholder="noc-backup-ssh" /></div>
          <div class="f"><label>Tipo *</label><Select v-model="f.kind" :options="CRED_KINDS" optionLabel="label" optionValue="value" /></div></div>
        <div class="f" v-if="f.kind !== 'api_token'"><label>Usuário</label><InputText v-model="f.username" /></div>
        <div class="f" v-if="f.kind === 'ssh_key'"><label>Chave privada {{ f.id ? '(armazenada; cole só para trocar)' : '*' }}</label>
          <Textarea v-model="f.secret" rows="6" class="mono" placeholder="-----BEGIN OPENSSH PRIVATE KEY-----" /></div>
        <div class="f" v-else><label>{{ f.kind === 'api_token' ? 'Token de API' : 'Senha' }} {{ f.id ? '' : '*' }}</label>
          <Password v-model="f.secret" :feedback="false" toggleMask fluid autocomplete="new-password"
            :placeholder="f.id && f.has_secret ? '•••••••• (salvo; digite só para trocar)' : ''" /></div>
        <Message v-if="f.id" :severity="f.has_secret ? 'success' : 'warn'" :closable="false" size="small">
          <template v-if="f.has_secret">{{ f.kind === 'api_token' ? 'Token armazenado e cifrado' : f.kind === 'ssh_key' ? 'Chave armazenada e cifrada' : 'Senha armazenada e cifrada' }} (alterado em {{ dt(f.secret_changed_at) }}). Por segurança o segredo nunca volta para a tela; deixe o campo vazio para manter.</template>
          <template v-else>Nenhum segredo armazenado. Informe a senha e salve.</template></Message>
        <div class="f" v-if="f.kind !== 'api_token'">
          <label>{{ f.kind === 'ssh_key' ? 'Passphrase da chave' : 'Senha de enable' }} (opcional)</label>
          <Password v-if="f.extra !== undefined" v-model="f.extra" :feedback="false" toggleMask fluid autocomplete="new-password" />
          <Button v-else label="Alterar" text size="small" @click="f.extra = ''" />
          <span class="hint">Usada por templates com enable (Cisco IOS/ASA).</span></div>
        <div class="f"><label>Descrição</label><InputText v-model="f.description" /></div>
        <div class="row end"><Button label="Cancelar" text @click="dialog = false" />
          <Button label="Salvar" icon="pi pi-lock" @click="save" :disabled="!f.name || (!f.id && !f.secret)" /></div>
      </div>
    </Dialog>
  </div>
</template>
