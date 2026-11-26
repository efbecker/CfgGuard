# CfgGuard — Estrutura do Repositório

```
CfgGuard/
├── install.sh                      # instalação/atualização idempotente (curl | sudo bash)
├── README.md
├── LICENSE
├── CHANGELOG.md
├── .github/
│   └── workflows/
│       ├── ci.yml                  # lint, testes, build do frontend, shellcheck do install.sh
│       └── release.yml             # tag → tarball com frontend já compilado (opcional)
│
├── docs/
│   ├── 01-arquitetura.md
│   ├── 02-modelo-de-dados.md
│   ├── 03-estrutura-do-repositorio.md
│   ├── 04-plano-de-implementacao.md
│   ├── schema/initial.sql
│   └── adr/                        # Architecture Decision Records (uma decisão por arquivo)
│
├── backend/
│   ├── pyproject.toml              # dependências e entry points (drivers, CLI)
│   ├── alembic.ini
│   ├── migrations/                 # Alembic (versions/0001_initial.py …)
│   ├── cfgguard/
│   │   ├── main.py                 # app factory FastAPI (modo normal x modo setup)
│   │   ├── settings.py             # lê /etc/cfgguard/cfgguard.env
│   │   ├── db/
│   │   │   ├── session.py          # engine async, LISTEN/NOTIFY
│   │   │   └── models/             # SQLAlchemy: users, customers, devices, targets, versions, jobs…
│   │   ├── schemas/                # Pydantic (entrada/saída da API)
│   │   ├── api/
│   │   │   ├── deps.py             # sessão, usuário atual, RBAC, CSRF
│   │   │   └── routers/            # auth, customers, devices, targets, versions, diff, jobs,
│   │   │                           # dashboard, events (SSE), credentials, templates, schedules,
│   │   │                           # retention, ldap, users, audit, dbbackups, provisioning, setup
│   │   ├── services/               # regras de negócio (backup, versionamento, diff, retenção, auditoria)
│   │   ├── auth/                   # local (argon2id), ldap (ldap3), sessões, permissões
│   │   ├── security/
│   │   │   ├── crypto.py           # AES-256-GCM, rotação de chave
│   │   │   └── redact.py           # mascara segredos em logs
│   │   ├── collectors/
│   │   │   ├── base.py             # protocolo CollectorDriver, ConfigArtifact, TargetSpec
│   │   │   ├── registry.py         # carrega drivers via entry points
│   │   │   ├── fortios_api.py      # FortiGate REST (global + VDOMs, GET/POST por versão)
│   │   │   ├── ssh_generic.py      # Scrapli + command_templates
│   │   │   ├── netmiko_driver.py   # fallback para plataformas exóticas
│   │   │   └── normalize.py        # limpeza de linhas voláteis + hash
│   │   ├── worker/
│   │   │   ├── queue.py            # dequeue SKIP LOCKED, heartbeat, retry/backoff
│   │   │   ├── runner.py           # loop asyncio com semáforo de concorrência
│   │   │   ├── scheduler.py        # croniter + advisory lock
│   │   │   └── tasks/              # device_backup, vdom_discovery, retention_purge, db_backup
│   │   ├── provisioning/
│   │   │   ├── local.py            # chama o helper via sudo restrito
│   │   │   ├── remote_ssh.py       # asyncssh + sudo no servidor dedicado
│   │   │   ├── steps.py            # passos idempotentes com log em streaming
│   │   │   └── templates/          # postgresql.conf.d/cfgguard.conf.j2, pg_hba.conf.j2
│   │   └── cli.py                  # cfgguard-admin: migrate, create-admin, rotate-key, seed
│   ├── seeds/
│   │   ├── device_types.yaml
│   │   ├── platforms.yaml
│   │   └── command_templates/      # cisco_ios.yaml, cisco_nxos.yaml, junos.yaml,
│   │                               # routeros.yaml, huawei_vrp.yaml, comware.yaml, fortios_ssh.yaml
│   └── tests/
│       ├── unit/
│       ├── integration/            # PostgreSQL real (CI service container)
│       └── fakes/                  # servidor SSH e API FortiOS simulados para teste de carga
│
├── frontend/
│   ├── package.json
│   ├── vite.config.ts
│   ├── tailwind.config.ts
│   └── src/
│       ├── main.ts
│       ├── router/                 # rotas + guarda de perfil
│       ├── stores/                 # Pinia: auth, ui (tema), dashboard (SSE)
│       ├── api/                    # cliente tipado gerado do OpenAPI
│       ├── components/             # StatusBadge, HealthCounter, TargetGrid, DiffViewer, LiveLog…
│       ├── layouts/                # AppLayout (menu lateral), WallLayout (sem chrome, fullscreen)
│       ├── views/
│       │   ├── LoginView.vue
│       │   ├── DashboardView.vue
│       │   ├── NocWallView.vue     # 1920x1080, fullscreen, tempo real
│       │   ├── customers/  devices/  versions/ (lista, diff, download)  jobs/
│       │   ├── admin/              # credenciais, templates, agendas, retenção, usuários,
│       │   │                       # LDAP, auditoria, backup do banco, provisionamento
│       │   └── setup/              # assistente de primeira execução
│       └── styles/                 # tokens de tema claro/escuro
│
└── deploy/
    ├── systemd/
    │   ├── cfgguard-web.service
    │   ├── cfgguard-scheduler.service
    │   └── cfgguard-worker@.service
    ├── apache/
    │   └── cfgguard.conf.tpl       # VirtualHost 80→443, SPA, proxy /api, SSE, /ws, headers de segurança
    ├── sudoers/
    │   └── cfgguard                # permite só o helper de provisionamento local
    ├── scripts/
    │   └── provision-local-pg.sh   # instala/configura PostgreSQL local (chamado via sudo)
    └── logrotate/
        └── cfgguard
```

## Convenções

- **Monorepo** simples: `backend/` e `frontend/` versionados juntos; uma tag Git = uma versão instalável.
- `install.sh` na raiz para a URL raw ficar curta: `curl -sSL https://raw.githubusercontent.com/efbecker/CfgGuard/main/install.sh | sudo bash`.
- O `install.sh` aceita `--version <tag>`, `--with-local-db`, `--domain <fqdn>`, `--cert <pem> --key <pem>` (ou gera autoassinado) e pode ser re-executado para atualizar: faz `git fetch`/checkout da tag, atualiza o venv, compila o frontend, roda `alembic upgrade head` e reinicia os serviços.
