<script setup>
import { computed, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useAuth } from '../stores/auth'
import { useTheme } from '../stores/theme'

const auth = useAuth()
const theme = useTheme()
const route = useRoute()
const router = useRouter()
const collapsed = ref(false)

const groups = computed(() => [
  { label: 'Operação', items: [
    { to: '/', icon: 'pi pi-chart-bar', label: 'Visão geral' },
    { to: '/wall', icon: 'pi pi-desktop', label: 'Painel NOC (telão)' },
    { to: '/devices', icon: 'pi pi-server', label: 'Ativos' },
    { to: '/customers', icon: 'pi pi-building', label: 'Clientes' },
    { to: '/jobs', icon: 'pi pi-history', label: 'Execuções' },
  ] },
  { label: 'Configuração', items: [
    { to: '/admin/credentials', icon: 'pi pi-key', label: 'Credenciais', role: 'operator' },
    { to: '/admin/templates', icon: 'pi pi-code', label: 'Templates de comando' },
    { to: '/admin/catalog', icon: 'pi pi-tags', label: 'Tipos e plataformas' },
    { to: '/admin/schedules', icon: 'pi pi-calendar', label: 'Agendas e retenção' },
    { to: '/admin/settings', icon: 'pi pi-sliders-h', label: 'Configurações gerais' },
  ] },
  { label: 'Administração', items: [
    { to: '/admin/users', icon: 'pi pi-users', label: 'Usuários', role: 'admin' },
    { to: '/admin/ldap', icon: 'pi pi-sitemap', label: 'Active Directory', role: 'admin' },
    { to: '/admin/https', icon: 'pi pi-lock', label: 'Domínio & HTTPS', role: 'admin' },
    { to: '/admin/kiosk', icon: 'pi pi-tablet', label: 'Telão do NOC', role: 'admin' },
    { to: '/admin/db-backups', icon: 'pi pi-database', label: 'Backup do banco', role: 'admin' },
    { to: '/admin/database', icon: 'pi pi-cog', label: 'Banco de dados', role: 'admin' },
    { to: '/admin/audit', icon: 'pi pi-eye', label: 'Auditoria', role: 'admin' },
  ] },
])

function active(to) {
  if (to === '/') return route.path === '/'
  return route.path.startsWith(to)
}

async function logout() {
  await auth.logout()
  router.push('/login')
}
</script>

<template>
  <div class="shell" :class="{ collapsed }">
    <aside class="side">
      <div class="brand" @click="router.push('/')">
        <img src="/favicon.svg" alt="" />
        <span v-if="!collapsed">CfgGuard</span>
      </div>
      <nav>
        <div v-for="g in groups" :key="g.label" class="grp">
          <div v-if="!collapsed" class="grp-l">{{ g.label }}</div>
          <template v-for="it in g.items" :key="it.to">
            <RouterLink v-if="!it.role || auth.can(it.role)" :to="it.to" class="nav" :class="{ on: active(it.to) }"
              v-tooltip.right="collapsed ? it.label : null">
              <i :class="it.icon" /><span v-if="!collapsed">{{ it.label }}</span>
            </RouterLink>
            <span v-else class="nav locked" v-tooltip.right="`Requer perfil ${it.role === 'admin' ? 'Administrador' : 'Analista NOC'}`">
              <i :class="it.icon" /><span v-if="!collapsed">{{ it.label }}</span><i v-if="!collapsed" class="pi pi-lock lk" />
            </span>
          </template>
        </div>
      </nav>
      <button class="collapse" @click="collapsed = !collapsed" :aria-label="collapsed ? 'Expandir menu' : 'Recolher menu'">
        <i :class="collapsed ? 'pi pi-angle-double-right' : 'pi pi-angle-double-left'" />
      </button>
    </aside>
    <div class="main">
      <header class="top">
        <div class="title">{{ route.meta.title }}</div>
        <div class="row">
          <Button :icon="theme.dark ? 'pi pi-sun' : 'pi pi-moon'" text rounded severity="secondary" @click="theme.toggle()"
            v-tooltip.bottom="theme.dark ? 'Tema claro' : 'Tema escuro'" aria-label="Alternar tema" />
          <div class="who">
            <div class="n">{{ auth.user?.display_name || auth.user?.username }}</div>
            <div class="r">{{ auth.user?.role_label }}<span v-if="auth.user?.auth_source === 'ldap'"> · AD</span></div>
          </div>
          <Button icon="pi pi-sign-out" text rounded severity="secondary" @click="logout" v-tooltip.bottom="'Sair'" aria-label="Sair" />
        </div>
      </header>
      <main class="content"><RouterView /></main>
    </div>
  </div>
</template>

<style scoped>
.shell { display: grid; grid-template-columns: 240px 1fr; min-height: 100vh; }
.shell.collapsed { grid-template-columns: 64px 1fr; }
.side { background: var(--cg-sidebar); color: var(--cg-sidebar-text); display: flex; flex-direction: column; position: sticky; top: 0; height: 100vh; overflow-y: auto; }
.brand { display: flex; align-items: center; gap: 10px; padding: 16px; font-weight: 700; font-size: 1.15rem; color: #fff; cursor: pointer; }
.brand img { width: 28px; height: 28px; }
nav { flex: 1; padding: 0 8px; }
.grp { margin-bottom: 14px; }
.grp-l { font-size: .7rem; text-transform: uppercase; letter-spacing: .08em; opacity: .55; padding: 6px 10px; }
.nav { display: flex; align-items: center; gap: 10px; padding: 8px 10px; border-radius: 8px; color: var(--cg-sidebar-text); font-size: .92rem; }
.nav:hover { background: rgba(255,255,255,.05); text-decoration: none; color: #fff; }
.nav.on { background: rgba(6,182,212,.15); color: #67e8f9; }
.nav.locked { opacity: .45; cursor: not-allowed; }
.nav .lk { margin-left: auto; font-size: .75rem; }
.collapse { background: none; border: 0; color: var(--cg-sidebar-text); padding: 12px; cursor: pointer; }
.main { min-width: 0; display: flex; flex-direction: column; }
.top { display: flex; align-items: center; justify-content: space-between; padding: 10px 24px; border-bottom: 1px solid var(--cg-border); background: var(--cg-panel); position: sticky; top: 0; z-index: 5; }
.top .title { font-weight: 600; font-size: 1.05rem; }
.who { text-align: right; line-height: 1.2; }
.who .n { font-weight: 600; font-size: .9rem; }
.who .r { color: var(--cg-muted); font-size: .78rem; }
.content { padding: 24px; max-width: 1700px; width: 100%; }
@media (max-width: 800px) { .shell { grid-template-columns: 64px 1fr; } .content { padding: 14px; } }
</style>
