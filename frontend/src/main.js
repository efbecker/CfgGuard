import { createApp } from 'vue'
import { createPinia } from 'pinia'
import PrimeVue from 'primevue/config'
import { definePreset } from '@primeuix/themes'
import Aura from '@primeuix/themes/aura'
import ToastService from 'primevue/toastservice'
import ConfirmationService from 'primevue/confirmationservice'
import Tooltip from 'primevue/tooltip'
import 'primeicons/primeicons.css'
import './styles.css'

import Button from 'primevue/button'
import InputText from 'primevue/inputtext'
import InputNumber from 'primevue/inputnumber'
import Password from 'primevue/password'
import Textarea from 'primevue/textarea'
import Select from 'primevue/select'
import MultiSelect from 'primevue/multiselect'
import ToggleSwitch from 'primevue/toggleswitch'
import Checkbox from 'primevue/checkbox'
import DataTable from 'primevue/datatable'
import Column from 'primevue/column'
import Dialog from 'primevue/dialog'
import Tag from 'primevue/tag'
import Toast from 'primevue/toast'
import ConfirmDialog from 'primevue/confirmdialog'
import Message from 'primevue/message'
import Card from 'primevue/card'
import ProgressSpinner from 'primevue/progressspinner'
import IconField from 'primevue/iconfield'
import InputIcon from 'primevue/inputicon'
import SelectButton from 'primevue/selectbutton'
import Tabs from 'primevue/tabs'
import TabList from 'primevue/tablist'
import Tab from 'primevue/tab'
import TabPanels from 'primevue/tabpanels'
import TabPanel from 'primevue/tabpanel'

import App from './App.vue'
import router from './router'
import GuardedButton from './components/GuardedButton.vue'
import HealthTag from './components/HealthTag.vue'

const Preset = definePreset(Aura, {
  semantic: {
    primary: {
      50: '{cyan.50}', 100: '{cyan.100}', 200: '{cyan.200}', 300: '{cyan.300}', 400: '{cyan.400}',
      500: '{cyan.500}', 600: '{cyan.600}', 700: '{cyan.700}', 800: '{cyan.800}', 900: '{cyan.900}', 950: '{cyan.950}',
    },
    colorScheme: {
      dark: { surface: { 0: '#ffffff', 50: '#f1f5f9', 100: '#e2e8f0', 200: '#cbd5e1', 300: '#94a3b8', 400: '#64748b',
        500: '#475569', 600: '#334155', 700: '#1e293b', 800: '#131c2e', 900: '#0d1424', 950: '#080d18' } },
    },
  },
})

const app = createApp(App)
app.use(createPinia())
app.use(router)
app.use(PrimeVue, {
  theme: { preset: Preset, options: { darkModeSelector: '.app-dark', cssLayer: false } },
  locale: {
    accept: 'Sim', reject: 'Não', choose: 'Escolher', cancel: 'Cancelar', emptyMessage: 'Nenhum registro',
    emptyFilterMessage: 'Nenhum resultado', emptySelectionMessage: 'Nada selecionado', weak: 'Fraca', medium: 'Média',
    strong: 'Forte', passwordPrompt: 'Digite a senha', selectionMessage: '{0} selecionados',
  },
})
app.use(ToastService)
app.use(ConfirmationService)
app.directive('tooltip', Tooltip)

const comps = { Button, InputText, InputNumber, Password, Textarea, Select, MultiSelect, ToggleSwitch, Checkbox,
  DataTable, Column, Dialog, Tag, Toast, ConfirmDialog, Message, Card, ProgressSpinner, IconField, InputIcon,
  SelectButton, Tabs, TabList, Tab, TabPanels, TabPanel, GuardedButton, HealthTag }
for (const [n, c] of Object.entries(comps)) app.component(n, c)

app.mount('#app')
