<script setup>
import { nextTick, ref, watch } from 'vue'

const props = defineProps({ lines: { type: Array, default: () => [] }, height: { type: String, default: '360px' } })
const box = ref(null)
watch(() => props.lines.length, async () => {
  await nextTick()
  if (box.value) box.value.scrollTop = box.value.scrollHeight
})
</script>

<template>
  <pre ref="box" class="live-log" :style="{ height }"><template v-for="(l, i) in lines" :key="i"><span :class="{ err: /ERRO|FALHA|✖/.test(l), ok: /✔|OK/.test(l), step: /==>/.test(l) }">{{ l }}</span>
</template></pre>
</template>

<style scoped>
.live-log { background: #05080f; color: #cbd5e1; padding: 12px; border-radius: 8px; overflow: auto; margin: 0;
  font: 12.5px/1.5 ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; border: 1px solid var(--p-content-border-color); }
.err { color: #f87171; } .ok { color: #4ade80; } .step { color: #67e8f9; font-weight: 600; }
</style>
