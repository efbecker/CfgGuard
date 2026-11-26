<script setup>
import { onMounted, ref } from 'vue'
import { useConfirm } from 'primevue/useconfirm'
import { del, get, post, put } from '../../api'

const confirm = useConfirm()
const rows = ref([])
const platforms = ref([])
const dialog = ref(false)
const f = ref({})
async function load() {
  rows.value = await get('/api/command-templates')
  platforms.value = (await get('/api/platforms')).items
}
onMounted(load)
const lines = (a) => (a || []).join('\n')
const split = (s) => (s || '').split('\n').map((x) => x.trimEnd()).filter((x) => x.trim())
function open(t, copy = false) {
  f.value = t ? { ...t, pre: lines(t.pre_commands), cmds: lines(t.commands), strip: lines(t.strip_patterns) }
    : { name: '', platform_id: null, pre: '', cmds: '', strip: '', prompt_pattern: '', pager_pattern: '', enable_command: '', timeout_seconds: 120, description: '' }
  if (copy) { delete f.value.id; f.value.name = `${t.name} (cópia)` }
  dialog.value = true
}
async function save() {
  const body = { name: f.value.name, platform_id: f.value.platform_id, pre_commands: split(f.value.pre), commands: split(f.value.cmds),
    strip_patterns: split(f.value.strip), prompt_pattern: f.value.prompt_pattern || null, pager_pattern: f.value.pager_pattern || null,
    enable_command: f.value.enable_command || null, timeout_seconds: f.value.timeout_seconds, description: f.value.description || null }
  if (f.value.id) await put(`/api/command-templates/${f.value.id}`, body)
  else await post('/api/command-templates', body)
  dialog.value = false
  load()
}
function remove(t) {
  confirm.require({ header: 'Excluir template', message: `Excluir ${t.name}?`, acceptProps: { label: 'Excluir', severity: 'danger' },
    rejectProps: { label: 'Cancelar', text: true }, accept: async () => { await del(`/api/command-templates/${t.id}`); load() } })
}
const pLabel = (p) => `${p.vendor} · ${p.name}`
</script>

<template>
  <div>
    <div class="page-head">
      <div><h1>Templates de comando</h1><div class="sub">Como o CfgGuard extrai a configuração via SSH em cada fabricante/modelo</div></div>
      <GuardedButton role="admin" label="Novo template" icon="pi pi-plus" @click="open(null)" />
    </div>
    <div class="panel">
      <DataTable :value="rows" size="small">
        <Column field="name" header="Nome"><template #body="{ data }"><b>{{ data.name }}</b> <Tag v-if="data.is_builtin" value="padrão" severity="secondary" />
          <div class="small muted">{{ data.description }}</div></template></Column>
        <Column header="Plataforma"><template #body="{ data }">{{ data.vendor }} {{ data.platform_name }}</template></Column>
        <Column header="Comandos"><template #body="{ data }"><code class="small">{{ [...(data.pre_commands || []), ...(data.commands || [])].join(' ; ') || '(API)' }}</code></template></Column>
        <Column field="usage_count" header="Em uso" />
        <Column style="width: 140px"><template #body="{ data }">
          <GuardedButton role="admin" icon="pi pi-pencil" text size="small" @click="open(data)" />
          <GuardedButton role="admin" icon="pi pi-copy" text size="small" @click="open(data, true)" />
          <GuardedButton role="admin" icon="pi pi-trash" text size="small" severity="danger" @click="remove(data)" :disabled="data.usage_count > 0" /></template></Column>
      </DataTable>
    </div>
    <Dialog v-model:visible="dialog" :header="f.id ? 'Editar template' : 'Novo template'" modal :style="{ width: '780px', maxWidth: '96vw' }">
      <div class="form">
        <div class="two"><div class="f"><label>Nome *</label><InputText v-model="f.name" /></div>
          <div class="f"><label>Plataforma</label><Select v-model="f.platform_id" :options="platforms" :optionLabel="pLabel" optionValue="id" showClear /></div></div>
        <div class="two">
          <div class="f"><label>Pré-comandos (um por linha)</label><Textarea v-model="f.pre" rows="3" class="mono" placeholder="terminal length 0" /><span class="hint">Desativam paginação, ajustam largura etc.</span></div>
          <div class="f"><label>Comandos de extração * (um por linha)</label><Textarea v-model="f.cmds" rows="3" class="mono" placeholder="show running-config" /><span class="hint">A saída de todos é concatenada.</span></div>
        </div>
        <div class="three">
          <div class="f"><label>Regex do prompt</label><InputText v-model="f.prompt_pattern" class="mono" /></div>
          <div class="f"><label>Regex do paginador</label><InputText v-model="f.pager_pattern" class="mono" placeholder="--More--" /></div>
          <div class="f"><label>Comando de enable</label><InputText v-model="f.enable_command" placeholder="enable" /></div>
        </div>
        <div class="f"><label>Linhas voláteis a ignorar no hash (regex, uma por linha)</label><Textarea v-model="f.strip" rows="3" class="mono" placeholder="^! Last configuration change" />
          <span class="hint">Evita versões "falsas" por timestamps e contadores. O arquivo baixado continua completo.</span></div>
        <div class="two"><div class="f"><label>Timeout por comando (s)</label><InputNumber v-model="f.timeout_seconds" :min="5" :max="3600" /></div>
          <div class="f"><label>Descrição</label><InputText v-model="f.description" /></div></div>
        <div class="row end"><Button label="Cancelar" text @click="dialog = false" /><Button label="Salvar" icon="pi pi-check" @click="save" :disabled="!f.name" /></div>
      </div>
    </Dialog>
  </div>
</template>
