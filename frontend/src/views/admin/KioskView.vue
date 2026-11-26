<script setup>
import { onMounted, ref } from 'vue'
import { del, get, post } from '../../api'
import { dt } from '../../format'

const rows = ref([])
const f = ref({ name: 'TV NOC', cidrs: '', expires_days: null })
const created = ref(null)
async function load() { rows.value = await get('/api/admin/kiosk-tokens') }
onMounted(load)
async function create() {
  const r = await post('/api/admin/kiosk-tokens', { name: f.value.name, expires_days: f.value.expires_days || null,
    allowed_cidrs: f.value.cidrs.split(/[\s,]+/).filter(Boolean) })
  created.value = location.origin + r.url_path
  load()
}
async function revoke(k) { await del(`/api/admin/kiosk-tokens/${k.id}`); load() }
</script>

<template>
  <div>
    <div class="page-head"><div><h1>Telão do NOC</h1><div class="sub">Links somente leitura do Painel NOC para TVs, sem login de analista</div></div></div>
    <div class="grid c2">
      <div class="panel form">
        <h2>Novo link de telão</h2>
        <div class="f"><label>Nome</label><InputText v-model="f.name" /></div>
        <div class="two"><div class="f"><label>Redes permitidas (opcional)</label><InputText v-model="f.cidrs" placeholder="10.20.30.0/24" /></div>
          <div class="f"><label>Expira em (dias)</label><InputNumber v-model="f.expires_days" placeholder="nunca" /></div></div>
        <div class="row end"><Button label="Gerar link" icon="pi pi-link" @click="create" :disabled="!f.name" /></div>
        <Message v-if="created" severity="success" :closable="false">Abra este endereço no navegador da TV e pressione <b>F</b> para tela cheia (o link só é exibido agora):<br />
          <code style="word-break: break-all">{{ created }}</code></Message>
      </div>
      <div class="panel">
        <h2>Links existentes</h2>
        <DataTable :value="rows" size="small">
          <Column field="name" header="Nome" />
          <Column header="Redes"><template #body="{ data }">{{ (data.allowed_cidrs || []).join(', ') || 'qualquer' }}</template></Column>
          <Column header="Expira"><template #body="{ data }">{{ data.expires_at ? dt(data.expires_at) : 'nunca' }}</template></Column>
          <Column header="Status"><template #body="{ data }"><Tag :severity="data.revoked_at ? 'contrast' : 'success'" :value="data.revoked_at ? 'revogado' : 'ativo'" /></template></Column>
          <Column style="width: 60px"><template #body="{ data }"><Button v-if="!data.revoked_at" icon="pi pi-ban" text severity="danger" size="small" @click="revoke(data)" v-tooltip="'Revogar'" /></template></Column>
        </DataTable>
      </div>
    </div>
  </div>
</template>
