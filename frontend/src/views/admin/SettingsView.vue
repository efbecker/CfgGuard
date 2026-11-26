<script setup>
import { onMounted, ref } from 'vue'
import { useToast } from 'primevue/usetoast'
import { get, put } from '../../api'
import { useAuth } from '../../stores/auth'

const toast = useToast()
const auth = useAuth()
const s = ref(null)
onMounted(async () => { s.value = await get('/api/admin/settings') })
async function save() {
  s.value = await put('/api/admin/settings', s.value)
  toast.add({ severity: 'success', summary: 'Configurações salvas', life: 2500 })
}
</script>

<template>
  <div v-if="s">
    <div class="page-head"><div><h1>Configurações gerais</h1></div>
      <GuardedButton role="admin" label="Salvar" icon="pi pi-check" @click="save" /></div>
    <div class="grid c2">
      <div class="panel form"><h2>Backups e alertas</h2>
        <div class="f"><label>Considerar atrasado após (horas sem sucesso)</label><InputNumber v-model="s['backup.stale_after_hours']" :min="1" :disabled="!auth.can('admin')" /></div>
        <div class="f"><label>Timeout de conexão (s)</label><InputNumber v-model="s['worker.ssh_timeout_s']" :min="5" :max="300" :disabled="!auth.can('admin')" /></div>
        <div class="row"><ToggleSwitch v-model="s['normalize.fortios_enc']" :disabled="!auth.can('admin')" inputId="enc" />
          <label for="enc">Ignorar senhas <code>ENC</code> re-cifradas do FortiOS ao detectar mudanças</label></div>
        <div class="f"><label>Atualização de segurança do telão (s)</label><InputNumber v-model="s['ui.wall_refresh_s']" :min="10" :disabled="!auth.can('admin')" /></div>
      </div>
      <div class="panel form"><h2>Manutenção</h2>
        <div class="f"><label>Cron do expurgo de retenção</label><InputText v-model="s['retention.purge_cron']" class="mono" :disabled="!auth.can('admin')" /></div>
        <div class="f"><label>Manter histórico de execuções (dias)</label><InputNumber v-model="s['jobs.keep_days']" :min="1" :disabled="!auth.can('admin')" /></div>
        <div class="f"><label>Manter auditoria (dias)</label><InputNumber v-model="s['audit.keep_days']" :min="30" :disabled="!auth.can('admin')" /></div>
      </div>
    </div>
  </div>
</template>
