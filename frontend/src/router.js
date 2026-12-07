import { createRouter, createWebHistory } from 'vue-router'
import { useAuth } from './stores/auth'

const AppLayout = () => import('./layouts/AppLayout.vue')

const routes = [
  { path: '/login', name: 'login', component: () => import('./views/LoginView.vue'), meta: { public: true } },
  { path: '/setup', name: 'setup', component: () => import('./views/SetupView.vue'), meta: { public: true } },
  { path: '/wall', name: 'wall', component: () => import('./views/WallView.vue'), meta: { public: true, wall: true } },
  {
    path: '/', component: AppLayout, children: [
      { path: '', name: 'dashboard', component: () => import('./views/DashboardView.vue'), meta: { title: 'Visão geral' } },
      { path: 'devices', name: 'devices', component: () => import('./views/DevicesView.vue'), meta: { title: 'Ativos' } },
      { path: 'devices/:id', name: 'device', component: () => import('./views/DeviceDetailView.vue'), meta: { title: 'Ativo' } },
      { path: 'versions/:id', name: 'version', component: () => import('./views/VersionView.vue'), meta: { title: 'Configuração' } },
      { path: 'diff', name: 'diff', component: () => import('./views/DiffView.vue'), meta: { title: 'Comparar versões' } },
      { path: 'customers', name: 'customers', component: () => import('./views/CustomersView.vue'), meta: { title: 'Clientes' } },
      { path: 'jobs', name: 'jobs', component: () => import('./views/JobsView.vue'), meta: { title: 'Execuções' } },
      { path: 'admin/credentials', name: 'credentials', component: () => import('./views/admin/CredentialsView.vue'), meta: { title: 'Credenciais', role: 'operator' } },
      { path: 'admin/templates', name: 'templates', component: () => import('./views/admin/TemplatesView.vue'), meta: { title: 'Templates de comando' } },
      { path: 'admin/catalog', name: 'catalog', component: () => import('./views/admin/CatalogView.vue'), meta: { title: 'Tipos e plataformas' } },
      { path: 'admin/schedules', name: 'schedules', component: () => import('./views/admin/SchedulesView.vue'), meta: { title: 'Agendas e retenção' } },
      { path: 'admin/users', name: 'users', component: () => import('./views/admin/UsersView.vue'), meta: { title: 'Usuários', role: 'admin' } },
      { path: 'admin/ldap', name: 'ldap', component: () => import('./views/admin/LdapView.vue'), meta: { title: 'Active Directory / LDAP', role: 'admin' } },
      { path: 'admin/audit', name: 'audit', component: () => import('./views/admin/AuditView.vue'), meta: { title: 'Auditoria', role: 'admin' } },
      { path: 'admin/db-backups', name: 'dbbackups', component: () => import('./views/admin/DbBackupsView.vue'), meta: { title: 'Backup do banco', role: 'admin' } },
      { path: 'admin/database', name: 'database', component: () => import('./views/admin/DatabaseView.vue'), meta: { title: 'Banco de dados', role: 'admin' } },
      { path: 'admin/https', name: 'https', component: () => import('./views/admin/HttpsView.vue'), meta: { title: 'Domínio & HTTPS', role: 'admin' } },
      { path: 'admin/kiosk', name: 'kiosk', component: () => import('./views/admin/KioskView.vue'), meta: { title: 'Telão do NOC', role: 'admin' } },
      { path: 'admin/settings', name: 'settings', component: () => import('./views/admin/SettingsView.vue'), meta: { title: 'Configurações gerais' } },
      { path: 'forbidden', name: 'forbidden', component: () => import('./views/ForbiddenView.vue'), meta: { title: 'Acesso negado' } },
    ],
  },
  { path: '/:pathMatch(.*)*', redirect: '/' },
]

const router = createRouter({ history: createWebHistory(), routes })

let setupChecked = false
router.beforeEach(async (to) => {
  if (!setupChecked && to.name !== 'setup') {
    try {
      const st = await (await fetch('/api/setup/status')).json()
      if (st.needs_admin) return { name: 'setup' }
      setupChecked = true
    } catch { /* servidor fora do ar: segue e mostra o erro na tela */ }
  }
  if (to.meta.public) return true
  const auth = useAuth()
  if (!auth.loaded) await auth.load()
  if (!auth.user) return { name: 'login', query: { next: to.fullPath } }
  if (to.meta.role && !auth.can(to.meta.role)) return { name: 'forbidden', query: { need: to.meta.role, from: to.fullPath } }
  return true
})

export default router
