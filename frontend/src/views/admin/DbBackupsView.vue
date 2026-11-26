<script setup>
import { onMounted, ref } from 'vue'
import { useToast } from 'primevue/usetoast'
import { get, post, put } from '../../api'
import { bytes, dt, JOB_STATUS } from '../../format'
import { useLive } from '../../live'

const toast = useToast()
const data = ref(null)
const cfg = ref({})
async function load() {
  data.value = await get('/api/admin/db-backups')
  if (!cfg.value['dbbackup.cron']) cfg.value = { ...data.value.settings }
}
useLive(load, { debounceMs: 1500, intervalS: 30 })
async function run() {
  const r = await post('/api/admin/db-backups/run')
  toast.add({ severity: 'info', summary: 'Backup do banco iniciado', detail: `Execução #${r.job_id}`, life: 3000 })
}
async function save() {
  await put('/api/admin/settings', cfg.value)
  toast.add({ severity: 'success', summary: 'Configuração salva', life: 2000 })
  load()
}
</script>

<template>
  <div v-if="data">
    <div class="page-head"><div><h1>Backup do banco de dados</h1><div class="sub">pg_dump compactado (formato custom) em <code>{{ data.directory }}</code> · {{ bytes(data.total_bytes) }} em disco</div></div>
      <Button label="Backup agora" icon="pi pi-play" @click="run" /></div>
    <Message severity="warn" :closable="false">A chave mestra <code>/etc/cfgguard/master.key</code> não está no dump (por segurança). Guarde uma cópia dela em local seguro: sem ela as credenciais de um backup restaurado não podem ser decifradas.</Message>
    <div class="grid c3" style="margin-top: 16px">
      <div class="panel form">
        <h2>Agendamento e retenção</h2>
        <div class="row"><ToggleSwitch v-model="cfg['dbbackup.enabled']" inputId="dbe" /><label for="dbe">Backup automático habilitado</label></div>
        <div class="f"><label>Cron</label><InputText v-model="cfg['dbbackup.cron']" class="mono" /></div>
        <div class="f"><label>Manter últimos (dias)</label><InputNumber v-model="cfg['dbbackup.keep_days']" :min="1" /></div>
        <div class="small muted">Próxima execução: {{ dt(data.next_run_at) }}</div>
        <div class="row end"><Button label="Salvar" icon="pi pi-check" @click="save" /></div>
      </div>
      <div class="panel" style="grid-column: span 2">
        <h2>Histórico</h2>
        <DataTable :value="data.items" size="small" paginator :rows="15">
          <Column header="Data"><template #body="{ data: b }">{{ dt(b.started_at) }}</template></Column>
          <Column header="Status"><template #body="{ data: b }"><Tag :severity="b.deleted_at ? 'contrast' : JOB_STATUS[b.status]?.severity" :value="b.deleted_at ? 'Rotacionado' : (b.status === 'success' ? 'OK' : JOB_STATUS[b.status]?.label)" />
            <div v-if="b.error_message" class="small err-text">{{ b.error_message }}</div></template></Column>
          <Column header="Tamanho"><template #body="{ data: b }">{{ bytes(b.size_bytes) }}</template></Column>
          <Column header="Disparo"><template #body="{ data: b }">{{ b.trigger === 'manual' ? `manual · ${b.requested_by || ''}` : 'agendado' }}</template></Column>
          <Column header="Arquivo"><template #body="{ data: b }"><span class="mono small">{{ b.file_name }}</span></template></Column>
          <Column style="width: 60px"><template #body="{ data: b }"><a v-if="b.status === 'success' && !b.deleted_at" :href="`/api/admin/db-backups/${b.id}/download`"><Button icon="pi pi-download" text size="small" /></a></template></Column>
        </DataTable>
      </div>
    </div>
  </div>
</template>
