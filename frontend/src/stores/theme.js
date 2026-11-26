import { defineStore } from 'pinia'

export const useTheme = defineStore('theme', {
  state: () => ({ dark: document.documentElement.classList.contains('app-dark') }),
  actions: {
    toggle() {
      this.dark = !this.dark
      document.documentElement.classList.toggle('app-dark', this.dark)
      try { localStorage.setItem('cfgguard.theme', this.dark ? 'dark' : 'light') } catch { /* sem storage */ }
    },
  },
})
