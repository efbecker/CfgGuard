// Cliente HTTP: CSRF, erros amigáveis e redirecionamentos (login / setup).
import router from './router'

let toast = null
export function setToast(t) { toast = t }

function cookie(name) {
  const m = document.cookie.match(new RegExp('(?:^|; )' + name + '=([^;]*)'))
  return m ? decodeURIComponent(m[1]) : null
}

export function kioskToken() {
  return new URLSearchParams(location.search).get('kiosk') || sessionStorage.getItem('cfgguard.kiosk')
}

export class ApiError extends Error {
  constructor(status, detail) {
    const msg = typeof detail === 'string' ? detail : (detail && detail.message) || `Erro HTTP ${status}`
    super(msg)
    this.status = status
    this.detail = detail
  }
}

export async function api(path, { method = 'GET', body, quiet = false, raw = false } = {}) {
  const headers = { Accept: 'application/json' }
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  if (method !== 'GET') { const c = cookie('cfgguard_csrf'); if (c) headers['X-CSRF-Token'] = c }
  const k = kioskToken(); if (k) headers['X-Kiosk-Token'] = k
  let res
  try {
    res = await fetch(path, { method, headers, body: body !== undefined ? JSON.stringify(body) : undefined, credentials: 'same-origin' })
  } catch (e) {
    const err = new ApiError(0, 'Servidor indisponível. Verifique a conexão.')
    if (!quiet && toast) toast.add({ severity: 'error', summary: 'Sem conexão', detail: err.message, life: 5000 })
    throw err
  }
  if (raw) return res
  let data = null
  const ct = res.headers.get('content-type') || ''
  if (ct.includes('json')) data = await res.json()
  else data = await res.text()
  if (res.ok) return data
  const detail = data && data.detail !== undefined ? data.detail : data
  const err = new ApiError(res.status, detail)
  const code = detail && detail.code
  if (res.status === 503 && code === 'setup_required') { router.push('/setup'); throw err }
  if (res.status === 401 && !path.startsWith('/api/auth/login') && !k) {
    const cur = router.currentRoute.value
    if (cur.name !== 'login') router.push({ name: 'login', query: { next: cur.fullPath } })
    throw err
  }
  if (!quiet && toast) {
    if (res.status === 403 && code === 'forbidden') {
      toast.add({ severity: 'warn', summary: 'Privilégio insuficiente', detail: err.message, life: 6000 })
    } else {
      toast.add({ severity: 'error', summary: 'Erro', detail: err.message, life: 6000 })
    }
  }
  throw err
}

export const get = (p, o) => api(p, o)
export const post = (p, body, o = {}) => api(p, { ...o, method: 'POST', body: body ?? {} })
export const put = (p, body, o = {}) => api(p, { ...o, method: 'PUT', body })
export const patch = (p, body, o = {}) => api(p, { ...o, method: 'PATCH', body })
export const del = (p, o = {}) => api(p, { ...o, method: 'DELETE' })
