# CfgGuard — Stack e Arquitetura

> Status: implementado (v0.1.0). Este documento descreve a arquitetura como ela está no código.

## 1. Stack escolhida

| Camada | Escolha | Por quê |
|---|---|---|
| Backend / API | **Python 3.13** (nativo do Debian 13) + **FastAPI** + **Uvicorn** | Ecossistema de automação de rede mais maduro que existe (asyncssh, ldap3, httpx). `asyncio` nativo permite centenas de conexões SSH/HTTP simultâneas com pouca RAM. Tipagem com Pydantic v2 e OpenAPI automático (`/api/docs`). |
| Acesso a dados / migrações | **asyncpg** com SQL explícito + migrações SQL numeradas (`backend/cfgguard/migrations/NNNN_*.sql`) | Sem ORM: o esquema SQL é a fonte da verdade, as consultas do painel são legíveis e o runner de migrações tem 30 linhas (transação + advisory lock). |
| Coleta SSH | **asyncssh** com driver `ssh_generic` dirigido por templates | Shell interativo com detecção de prompt, paginador (`--More--`), enable e limpeza de ANSI/backspace. Novos fabricantes = novo template na interface, sem código. Drivers específicos podem ser adicionados por *entry point*. |
| Coleta API | **httpx** (async, HTTP/2, TLS configurável) | Cliente FortiOS REST e futuros fabricantes. |
| Fila / workers | **Fila própria no PostgreSQL** (`SELECT … FOR UPDATE SKIP LOCKED` + `LISTEN/NOTIFY`) | Zero componentes extras (sem Redis/RabbitMQ). A tabela de jobs é ao mesmo tempo fila, histórico e fonte do Painel NOC. Escala horizontal subindo mais instâncias `cfgguard-worker@N`. |
| Agendador | Serviço `cfgguard-scheduler` com **croniter** + *advisory lock* | Lê as agendas do banco, calcula `next_run_at` (com fuso e espalhamento) e enfileira jobs; dispara expurgo e backup do banco; recupera jobs de workers que morreram. O lock garante um único agendador ativo. |
| Criptografia | **cryptography** — AES-256-GCM, envelope com `key_version` | Chave mestra fora do banco (`/etc/cfgguard/master.key`, 0600). Permite rotação de chave. |
| Senhas locais | **argon2id** (argon2-cffi) | Recomendação OWASP atual. |
| AD / LDAP | **ldap3** (LDAPS e StartTLS) | Puro Python, sem dependências nativas, suporta *bind* de serviço + busca de grupos aninhados. |
| Frontend | **Vue 3 + Vite + PrimeVue 4** (tema Aura) | DataTable de alta densidade, tema escuro nativo e componentes prontos — acabamento corporativo com pouco código. A SPA compilada (`frontend/dist`) é versionada no Git e servida direto pelo Apache: o servidor **não precisa de Node.js**. |
| Diff visual | **difflib no servidor** + tabela lado a lado no navegador | Trechos iguais recolhidos (contexto de 5 linhas), navegação entre alterações, opção de arquivo completo. Leve, sem dependência pesada no cliente. |
| Tempo real | **Server-Sent Events** alimentado por `LISTEN/NOTIFY` | Mais simples que WebSocket para fluxo servidor → navegador; passa limpo pelo `mod_proxy_http` (`flushpackets=on`). Também usado no log ao vivo do provisionador. |
| Banco | **PostgreSQL 17** (Debian 13) com compressão TOAST **lz4** | Textos de configuração comprimidos de forma transparente; deduplicação por SHA-256. |
| Web server | **Apache2** (`mod_proxy`, `mod_proxy_http`, `mod_proxy_wstunnel`, `mod_ssl`, `mod_headers`) | Requisito do ambiente. Serve a SPA estática e faz proxy reverso de `/api`. |
| Processos | **systemd** | `cfgguard-web`, `cfgguard-scheduler`, `cfgguard-worker@.service` (template, N instâncias). |

**Por que não Go/Node no backend?** Go seria um pouco mais leve por processo, mas o diferencial do produto está na coleta multi-fabricante (prompts, paginação, comandos, limpeza de saída), e é em Python que essas bibliotecas estão maduras e mantidas pela comunidade de redes. O custo de recursos de um worker asyncio com 100 sessões SSH simultâneas fica na casa de ~150–250 MB de RAM, aceitável.

**Por que não HTMX/server-side?** Seria mais enxuto, mas o Painel NOC em tempo real, o diff lado a lado e o assistente de provisionamento com log ao vivo ficam bem mais polidos e fáceis de manter como SPA. O Node só é necessário no *build*; em produção o Apache serve arquivos estáticos.

## 2. Arquitetura resumida

```
                    Analistas NOC / TV do NOC (navegador)
                                   │ HTTPS
                    ┌──────────────▼──────────────┐
                    │ Apache2 (VirtualHost TLS)    │
                    │  /        → SPA estática     │
                    │  /api/*   → 127.0.0.1:8000   │
                    │  /api/events (SSE), /ws/*    │
                    └──────────────┬──────────────┘
                                   │
          ┌────────────────────────▼─────────────────────────┐
          │ cfgguard-web (FastAPI/Uvicorn)                     │
          │ auth local+LDAP · RBAC · auditoria · CRUD · diff   │
          │ download · SSE · assistente de provisionamento     │
          └───────┬──────────────────────────────▲────────────┘
                  │ INSERT jobs / NOTIFY          │ LISTEN job_events
          ┌───────▼──────────────────────────────┴────────────┐
          │                 PostgreSQL 17                      │
          │ metadados · credenciais cifradas · versões (lz4)   │
          │ fila de jobs · auditoria · configurações           │
          └───────▲──────────────────────────────▲────────────┘
                  │ SKIP LOCKED                   │ enfileira por cron
  ┌───────────────┴─────────────┐   ┌────────────┴───────────┐
  │ cfgguard-worker@1..N         │   │ cfgguard-scheduler      │
  │ asyncio + semáforo (ex. 50)  │   │ croniter + advisory lock│
  │ drivers: fortios_api,        │   │ expurgo/retention,      │
  │ ssh_generic, netmiko, …      │   │ backup do banco         │
  └───────┬──────────────────────┘   └─────────────────────────┘
          │ SSH 22 / HTTPS 443
   Firewalls · Roteadores de borda · Switches (centenas)
```

### 2.1 Fluxo de um backup

1. O scheduler (ou o botão **Backup Agora**) insere um job `device_backup` em `jobs` e emite `NOTIFY`.
2. Um worker pega o job com `FOR UPDATE SKIP LOCKED`, decifra a credencial **só em memória** e chama o driver da plataforma.
3. O driver devolve uma lista de *artefatos de configuração* — um por **alvo** (`config_targets`): o dispositivo inteiro, ou, no FortiGate, `global` + um por VDOM.
4. Cada artefato passa pelo **normalizador** (remove linhas voláteis: timestamps, contadores, `#conf_file_ver`, hashes de senha rotativos configuráveis por template) e recebe SHA-256.
5. Se o hash é igual ao da última versão do alvo → resultado `unchanged`, sem nova versão (deduplicação). Se mudou → grava o blob (comprimido via TOAST lz4) e uma nova linha em `config_versions` com estatísticas de diff (+/- linhas).
6. O worker atualiza o status do alvo/dispositivo e emite `NOTIFY job_events`; o web repassa por SSE ao Painel NOC.

### 2.2 FortiGate e VDOMs

- Descoberta automática de VDOMs via `GET /api/v2/cmdb/system/vdom` (job `vdom_discovery`, também executado a cada backup). VDOMs novos aparecem como alvos “sem cliente” para o analista vincular.
- Backup **global** (`scope=global`) e **por VDOM** (`scope=vdom&vdom=<nome>`) via `/api/v2/monitor/system/config/backup`. O driver detecta a versão do FortiOS e tenta POST com corpo JSON (7.4+) ou GET (versões anteriores), com fallback automático entre os dois.
- Em equipamentos sem VDOM, o alvo é único (`device`). Ao detectar multi-VDOM, o alvo vira `global` preservando o histórico.
- Senhas `ENC` que o FortiOS re-cifra a cada exportação são mascaradas só para o cálculo do hash (configurável), evitando versões falsas.
- Cada VDOM é um `config_target` com seu próprio `customer_id`, histórico, diff e retenção. O alvo `global` pertence ao cliente dono do equipamento.
- Fallback SSH: plataforma *Fortinet / FortiOS (SSH)* com o template `show` (configuração completa, sem separação por VDOM).

### 2.3 Drivers extensíveis

```python
class CollectorDriver(Protocol):
    name: ClassVar[str]                        # "fortios_api", "ssh_generic", ...
    async def test_connection(self, ctx) -> TestResult: ...
    async def discover_targets(self, ctx) -> list[TargetSpec]: ...
    async def collect(self, ctx) -> list[ConfigArtifact]: ...
```

Drivers são registrados por *entry points* Python (`cfgguard.collectors`); um novo fabricante com API = um módulo novo, sem tocar no núcleo. O `ssh_generic` é dirigido 100% por **templates de comando** editáveis na interface (pré-comandos como `terminal length 0`, comandos de extração, regex de prompt e de paginador, comando de enable, regex de linhas voláteis, timeout). Templates iniciais: FortiOS (SSH), Cisco IOS/IOS-XE, NX-OS, ASA, Juniper JunOS, MikroTik RouterOS, Huawei VRP, HPE Comware, Aruba AOS-CX, Dell OS10 e Linux genérico. Equipamentos legados: a tag `legacy-ssh` no ativo habilita algoritmos SSH antigos.

### 2.4 Segurança

- **Credenciais**: AES-256-GCM, nonce aleatório de 96 bits por registro, `key_version` para rotação (`cfgguard-admin rotate-key`). A chave mestra nunca vai para o banco nem para o backup do banco — o `pg_dump` sozinho não expõe segredos.
- **Sessões**: cookie `HttpOnly; Secure; SameSite=Strict`, token aleatório guardado como hash no banco, expiração ociosa + absoluta, proteção CSRF por *double-submit*.
- **RBAC**: `admin` (tudo, incluindo credenciais, LDAP, provisionamento), `operator` / Analista NOC (cadastros de ativos, Backup Agora, visualizar/baixar configs), `viewer` / Somente Leitura (consulta e diff; download configurável).
- **Auditoria**: login/logout/falha, visualização e download de configuração, criação/alteração de credenciais, Backup Agora, alterações de LDAP/retenção/provisionamento. Tabela *append-only* (sem UPDATE/DELETE para o usuário da aplicação; expurgo só por rotina própria).
- **Telão do NOC**: token de *kiosk* somente leitura e escopo apenas ao painel, para a TV não precisar de sessão de analista.
- **Modo setup**: enquanto não há banco configurado, a aplicação sobe apenas com o assistente, protegido por um token de uso único impresso pelo `install.sh`.
- **Privilégios**: a aplicação roda como usuário de sistema `cfgguard` sem shell. O provisionamento local do PostgreSQL usa uma regra `sudoers` que permite **somente** `/opt/cfgguard/deploy/scripts/provision-pg.sh` (root:root, valida todos os parâmetros). Workers e agendador rodam com `NoNewPrivileges` e `ProtectSystem=strict`.
- **Sem microsserviços**: um servidor, três serviços systemd (web, worker, agendador) e o PostgreSQL. Não há Redis, fila externa, Docker nem orquestrador.

### 2.5 Layout no servidor

| Caminho | Conteúdo |
|---|---|
| `/opt/cfgguard/` | checkout Git (tag de release) |
| `/opt/cfgguard/venv/` | virtualenv Python |
| `/opt/cfgguard/frontend/dist/` | SPA compilada (DocumentRoot) |
| `/etc/cfgguard/cfgguard.env` | configuração (concorrência, sessão, log) — 0640 root:cfgguard |
| `/etc/cfgguard/master.key` | chave mestra AES-256 — 0400 cfgguard |
| `/var/lib/cfgguard/db-backups/` | dumps do PostgreSQL |
| `/var/lib/cfgguard/provisioning/` | logs do assistente de provisionamento |
| `/etc/cfgguard/database.env` | DSN do banco (escrito pelo assistente, 0600 cfgguard) |
| journald | logs: `journalctl -u 'cfgguard-*' -f` |

### 2.6 Dimensionamento de referência

500 ativos, backup diário, 2 workers × 50 coletas simultâneas: uma janela completa em poucos minutos. Configs médias de 100 KB (FortiGate com VDOMs chega a 2–5 MB) com deduplicação e lz4 tendem a ocupar poucos GB/ano, controlados pela retenção.
