<script setup>
import { ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useAuth } from '../stores/auth'

const auth = useAuth()
const route = useRoute()
const router = useRouter()
const username = ref('')
const password = ref('')
const error = ref('')
const busy = ref(false)

async function submit() {
  error.value = ''
  busy.value = true
  try {
    await auth.login(username.value.trim(), password.value)
    router.replace(route.query.next || '/')
  } catch (e) {
    error.value = e.message
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div class="login">
    <form class="box" @submit.prevent="submit">
      <div class="logo"><img src="/favicon.svg" alt="" /><div><b>CfgGuard</b><span>Backup de configurações · NOC</span></div></div>
      <div class="form">
        <div class="f"><label for="u">Usuário</label>
          <InputText id="u" v-model="username" autocomplete="username" autofocus placeholder="usuário local ou do AD" /></div>
        <div class="f"><label for="p">Senha</label>
          <Password inputId="p" v-model="password" :feedback="false" toggleMask fluid autocomplete="current-password" /></div>
        <Message v-if="error" severity="error" :closable="false">{{ error }}</Message>
        <Button type="submit" label="Entrar" icon="pi pi-sign-in" :loading="busy" :disabled="!username || !password" />
      </div>
      <p class="muted small foot">Acesso restrito à equipe do NOC. Todas as ações são auditadas.</p>
    </form>
  </div>
</template>

<style scoped>
.login { min-height: 100vh; display: grid; place-items: center; padding: 16px;
  background: radial-gradient(1200px 600px at 20% 0%, rgba(6,182,212,.12), transparent), var(--cg-bg); }
.box { width: 100%; max-width: 380px; background: var(--cg-panel); border: 1px solid var(--cg-border); border-radius: 14px; padding: 28px; }
.logo { display: flex; gap: 12px; align-items: center; margin-bottom: 22px; }
.logo img { width: 40px; }
.logo b { display: block; font-size: 1.3rem; }
.logo span { color: var(--cg-muted); font-size: .85rem; }
.foot { margin: 18px 0 0; text-align: center; }
</style>
