import { defineStore } from 'pinia'
import { get, post } from '../api'

export const ROLE_LEVEL = { viewer: 1, operator: 2, admin: 3 }
export const ROLE_LABEL = { viewer: 'Somente Leitura', operator: 'Analista NOC', admin: 'Administrador' }

export const useAuth = defineStore('auth', {
  state: () => ({ user: null, loaded: false }),
  getters: {
    role: (s) => s.user?.role,
  },
  actions: {
    can(role) { return !!this.user && ROLE_LEVEL[this.user.role] >= ROLE_LEVEL[role] },
    async load() {
      try { this.user = await get('/api/auth/me', { quiet: true }) } catch { this.user = null }
      this.loaded = true
      return this.user
    },
    async login(username, password) {
      this.user = await post('/api/auth/login', { username, password }, { quiet: true })
      return this.user
    },
    async logout() {
      try { await post('/api/auth/logout', {}, { quiet: true }) } catch { /* sessão já expirada */ }
      this.user = null
    },
  },
})
