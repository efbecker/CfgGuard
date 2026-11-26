// Atualização em tempo real: SSE (/api/events) com debounce + refresh periódico de segurança.
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { kioskToken } from './api'

export function useLive(refresh, { debounceMs = 1500, intervalS = 30 } = {}) {
  const connected = ref(false)
  let es = null
  let timer = null
  let poll = null
  let retry = null

  const schedule = () => {
    clearTimeout(timer)
    timer = setTimeout(refresh, debounceMs)
  }

  function open() {
    const k = kioskToken()
    es = new EventSource('/api/events' + (k ? `?kiosk=${encodeURIComponent(k)}` : ''))
    es.onopen = () => { connected.value = true }
    es.addEventListener('hello', () => { connected.value = true })
    es.onmessage = schedule
    es.onerror = () => {
      connected.value = false
      es.close()
      clearTimeout(retry)
      retry = setTimeout(open, 5000)
    }
  }

  onMounted(() => {
    refresh()
    open()
    poll = setInterval(refresh, intervalS * 1000)
  })
  onBeforeUnmount(() => {
    if (es) es.close()
    clearTimeout(timer); clearTimeout(retry); clearInterval(poll)
  })
  return { connected }
}
