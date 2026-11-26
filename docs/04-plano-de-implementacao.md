# CfgGuard — Plano de Implementação por Etapas

Cada etapa termina com algo instalável pelo `install.sh` e utilizável pelo NOC. A ordem prioriza ter backups reais rodando cedo; o Painel NOC e o provisionador vêm depois, sobre uma base já estável.

## Etapa 0 — Fundação
- Esqueleto do monorepo, `pyproject.toml`, Vite + PrimeVue + Tailwind com tema claro/escuro.
- CI: ruff, mypy, pytest (PostgreSQL em container de serviço), build do frontend, shellcheck.
- `install.sh` v1: pacotes Debian (`python3-venv`, `apache2`, `nodejs`/`npm` do repositório Debian, `postgresql-client`), usuário `cfgguard`, venv, build, units systemd, VirtualHost Apache com TLS, geração da chave mestra. Opção `--with-local-db` instala o PostgreSQL local de forma não interativa (o assistente web chega na Etapa 6).
- Migração Alembic inicial a partir de `docs/schema/initial.sql`; `cfgguard-admin create-admin`.
- Módulo de criptografia AES-256-GCM com testes.

**Entrega:** portal sobe em `https://<host>/`, login local do admin.

## Etapa 1 — MVP de coleta e versionamento
- Autenticação local, sessões, CSRF, RBAC (admin / analista / leitura) e **auditoria** desde o primeiro endpoint.
- CRUD: clientes, tipos de ativo, plataformas, credenciais (segredo nunca volta para o navegador), templates de comando, dispositivos; filtros por cliente/tipo/tag; botão “Testar conexão”.
- Fila no PostgreSQL + `cfgguard-worker` (asyncio, concorrência configurável, retry com backoff, heartbeat).
- Drivers: **`fortios_api`** (global + VDOMs, descoberta de VDOMs, vínculo VDOM → cliente) e **`ssh_generic`** com seeds Cisco IOS/NX-OS, JunOS, RouterOS, Huawei VRP, Comware.
- Normalização + SHA-256 + deduplicação; histórico de versões; **diff lado a lado** (Monaco); download do arquivo.
- **Backup Agora** por ativo e em lote (seleção na tabela).

**Entrega:** o NOC cadastra ativos e faz backups manuais com histórico e diff.

## Etapa 2 — Agendamento, retenção e alertas
- `cfgguard-scheduler`: agendas diária / semanal / cron customizado, fuso, *jitter*, agenda padrão global.
- Políticas de retenção (dias e/ou nº de versões) globais, por ativo e por VDOM; job de **expurgo** automático com relatório do que foi removido; versões fixadas (baseline).
- Detecção de **atraso** (sem sucesso há mais de X horas) e de falhas consecutivas; tela de histórico de jobs com log.
- Teste de carga com dispositivos simulados (500 SSH fake + FortiOS fake) para calibrar concorrência.

**Entrega:** backups automáticos de centenas de ativos sem intervenção, com crescimento de disco controlado.

## Etapa 3 — Active Directory / LDAP
- Tela de configuração LDAP/LDAPS/StartTLS com upload de CA, **teste de conexão** e **teste de login** de um usuário (mostra grupos encontrados e perfil resultante).
- Mapeamento grupo do AD → perfil, com grupos aninhados; provisionamento automático do usuário no primeiro login; conta local de emergência sempre disponível.

**Entrega:** analistas entram com a conta do AD.

## Etapa 4 — Painel NOC (Wall Display)
- SSE alimentado por `LISTEN/NOTIFY` (sem polling).
- Layout dedicado 1920×1080: faixa de contadores (total, OK, falhas/alertas, atrasados, em execução), grid de alta densidade agrupado por cliente/criticidade com falhas e atrasos sempre no topo e em destaque, rotação automática de páginas quando não couber numa tela.
- Botão Fullscreen (API de Fullscreen, compatível com F11), relógio e indicador de “conexão ao vivo”, token de kiosk para a TV.
- Polimento geral do dark mode e do dashboard dos analistas.

**Entrega:** telão do NOC mostra a saúde de todos os backups de relance.

## Etapa 5 — Backup do próprio banco
- Job `db_backup` com `pg_dump -Fc` compactado, agenda configurável, retenção padrão de **14 dias** com rotação.
- Tela com histórico (data, tamanho, status, hash), **Backup Agora** e download (auditado).
- Lembrete na tela sobre o backup separado da chave mestra.

## Etapa 6 — Assistente de provisionamento do PostgreSQL
- **Modo setup** na primeira execução (sem banco), protegido por token impresso pelo `install.sh`.
- **Local:** helper via sudo restrito instala o PostgreSQL do Debian, aplica `conf.d/cfgguard.conf` (lz4, memória, conexões), cria usuário/banco com `scram-sha-256`.
- **Remoto via SSH:** asyncssh com usuário sudo; instala PostgreSQL, ajusta `listen_addresses`, SSL, `pg_hba.conf` (`hostssl` só a partir do IP da aplicação), cria usuário/banco, opcionalmente regra nftables; valida a conexão a partir da aplicação, roda as migrações e grava o DSN em `/etc/cfgguard/cfgguard.env`.
- Passos idempotentes (pode re-executar após falha) e **log em tempo real** no navegador via WebSocket.

**Entrega:** instalação 100% pelo navegador, com banco local ou dedicado.

## Etapa 7 — Endurecimento e release 1.0
- Rotação da chave mestra, expurgo de auditoria/jobs, headers de segurança e rate limit no login.
- Documentação de operação (backup/restauração, upgrade, troubleshooting), atualização via `install.sh` testada de uma versão para outra.
- Mais drivers por demanda (ex.: API de outros fabricantes) seguindo o protocolo de drivers.

## Pontos em aberto para validar com o NOC
1. Licença do projeto (sugestão: GPL-3.0 ou Apache-2.0).
2. O perfil “Somente Leitura” pode baixar arquivos de configuração, ou só visualizar?
3. Normalizar as senhas `ENC` do FortiOS (que mudam a cada exportação) para não gerar versões falsas — sim por padrão?
4. Notificações externas de falha (e-mail/Telegram/webhook) entram no escopo da 1.0?
