# CfgGuard — Estrutura do Repositório

```
CfgGuard/
├── install.sh                      # instalação/atualização idempotente (curl | sudo bash)
├── README.md
├── .github/workflows/ci.yml        # testes, lint, shellcheck e verificação do frontend compilado
├── docs/                           # este design
│
├── backend/
│   ├── pyproject.toml              # dependências e entry points (CLI cfgguard-admin, drivers)
│   ├── cfgguard/
│   │   ├── main.py                 # app FastAPI (modo setup x normal, serve a SPA sem Apache em dev)
│   │   ├── settings.py             # lê /etc/cfgguard/cfgguard.env e database.env
│   │   ├── db.py                   # pool asyncpg + runner de migrações SQL
│   │   ├── migrations/             # 0001_initial.sql, 0002_…
│   │   ├── seeds/                  # catálogo inicial (tipos, plataformas, templates, agendas, retenção)
│   │   ├── auth.py                 # sessões, argon2id, RBAC, CSRF, token de kiosk
│   │   ├── ldap_auth.py            # AD/LDAP (ldap3): teste, login, grupos aninhados, mapeamento
│   │   ├── audit.py                # trilha de auditoria
│   │   ├── security/               # crypto.py (AES-256-GCM), redact (mascara segredos em logs)
│   │   ├── collectors/             # base, fortios_api, ssh_generic, normalize, registro de drivers
│   │   ├── services/               # backup (versionamento/dedup), diff, retention, dbbackup, events
│   │   ├── worker.py               # consumidor da fila (SKIP LOCKED) — systemd cfgguard-worker@N
│   │   ├── scheduler.py            # cron + expurgo + backup do banco — systemd cfgguard-scheduler
│   │   ├── provisioning.py         # assistente PostgreSQL local / remoto SSH / existente
│   │   ├── routers/                # API REST (auth, inventory, devices, dashboard, admin, setup)
│   │   └── cli.py                  # cfgguard-admin migrate | create-admin | check
│   └── tests/
│       ├── test_unit.py            # pytest
│       ├── e2e_smoke.py            # teste ponta a ponta contra uma instância rodando
│       └── fakes/                  # SSH falso (Cisco-like, com --More-- e enable) e API FortiOS falsa (multi-VDOM)
│
├── frontend/
│   ├── package.json · vite.config.js · index.html
│   ├── dist/                       # SPA compilada, versionada (o servidor não precisa de Node.js)
│   └── src/
│       ├── main.js · router.js · api.js · live.js (SSE) · format.js · styles.css
│       ├── stores/                 # auth (perfis), theme (dark mode)
│       ├── layouts/AppLayout.vue
│       ├── components/             # GuardedButton (avisa o perfil necessário), HealthTag, DeviceForm, JobDialog, LiveLog
│       └── views/                  # Login, Setup, Dashboard, Wall (Painel NOC), Devices, DeviceDetail, Version, Diff,
│           └── admin/              #   Customers, Jobs + Credenciais, Templates, Catálogo, Agendas, Usuários, LDAP,
│                                   #   Auditoria, Backup do banco, Banco de dados, Telão, Configurações
└── deploy/
    ├── systemd/                    # cfgguard-web, cfgguard-scheduler, cfgguard-worker@
    ├── apache/cfgguard.conf.tpl    # VirtualHost 80→443, SPA, proxy /api, SSE, headers de segurança
    ├── sudoers/cfgguard            # permite só o script de provisionamento
    └── scripts/provision-pg.sh     # instala/configura PostgreSQL (local via sudo, remoto via SSH)
```

## Desenvolvimento

```bash
# backend
python3 -m venv .venv && .venv/bin/pip install -e 'backend[dev]'
export CFGGUARD_CONFIG_DIR=$PWD/.dev   # com cfgguard.env, master.key e setup.token
.venv/bin/uvicorn cfgguard.main:app --reload --port 8000
.venv/bin/python -m cfgguard.worker
.venv/bin/python -m cfgguard.scheduler

# frontend (proxy de /api para :8000)
cd frontend && npm install && npm run dev

# antes de commitar mudanças no frontend
cd frontend && npm run build          # atualiza frontend/dist (versionado)
```
