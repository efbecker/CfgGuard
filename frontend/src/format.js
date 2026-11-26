const rtf = new Intl.RelativeTimeFormat('pt-BR', { numeric: 'auto' })

export function dt(v) {
  if (!v) return '—'
  return new Date(v).toLocaleString('pt-BR', { dateStyle: 'short', timeStyle: 'medium' })
}

export function ago(v) {
  if (!v) return 'nunca'
  const s = (new Date(v).getTime() - Date.now()) / 1000
  const abs = Math.abs(s)
  if (abs < 60) return rtf.format(Math.round(s), 'second')
  if (abs < 3600) return rtf.format(Math.round(s / 60), 'minute')
  if (abs < 86400) return rtf.format(Math.round(s / 3600), 'hour')
  return rtf.format(Math.round(s / 86400), 'day')
}

export function bytes(n) {
  if (n == null) return '—'
  const u = ['B', 'KB', 'MB', 'GB', 'TB']
  let i = 0
  while (n >= 1024 && i < u.length - 1) { n /= 1024; i++ }
  return `${n.toFixed(i ? 1 : 0)} ${u[i]}`
}

export function duration(ms) {
  if (ms == null) return '—'
  if (ms < 1000) return `${ms} ms`
  const s = ms / 1000
  return s < 60 ? `${s.toFixed(1)} s` : `${Math.floor(s / 60)}m ${Math.round(s % 60)}s`
}

export const HEALTH = {
  ok: { label: 'OK', severity: 'success', icon: 'pi pi-check-circle' },
  changed: { label: 'Alterado', severity: 'info', icon: 'pi pi-pencil' },
  failed: { label: 'Falha', severity: 'danger', icon: 'pi pi-times-circle' },
  stale: { label: 'Atrasado', severity: 'warn', icon: 'pi pi-clock' },
  running: { label: 'Executando', severity: 'secondary', icon: 'pi pi-spin pi-spinner' },
  unknown: { label: 'Sem backup', severity: 'secondary', icon: 'pi pi-question-circle' },
  disabled: { label: 'Desativado', severity: 'contrast', icon: 'pi pi-ban' },
}

export const JOB_STATUS = {
  queued: { label: 'Na fila', severity: 'secondary' },
  running: { label: 'Executando', severity: 'info' },
  success: { label: 'Nova versão', severity: 'success' },
  unchanged: { label: 'Sem alteração', severity: 'success' },
  partial: { label: 'Parcial', severity: 'warn' },
  failed: { label: 'Falha', severity: 'danger' },
  timeout: { label: 'Timeout', severity: 'danger' },
  cancelled: { label: 'Cancelado', severity: 'contrast' },
}

export const JOB_KIND = {
  device_backup: 'Backup de ativo', retention_purge: 'Expurgo/retenção', db_backup: 'Backup do banco',
  vdom_discovery: 'Descoberta de VDOMs', db_backup_rotate: 'Rotação de backups',
}

export const ROLES = [
  { value: 'admin', label: 'Administrador' },
  { value: 'operator', label: 'Analista NOC' },
  { value: 'viewer', label: 'Somente Leitura' },
]

export const CRED_KINDS = [
  { value: 'ssh_password', label: 'SSH — usuário e senha' },
  { value: 'ssh_key', label: 'SSH — chave privada' },
  { value: 'api_token', label: 'Token de API' },
]

export function scopeLabel(t) {
  if (t.scope === 'vdom') return `VDOM ${t.vdom_name}`
  if (t.scope === 'global') return 'Global'
  return 'Configuração'
}
