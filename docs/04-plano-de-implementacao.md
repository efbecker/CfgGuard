# CfgGuard — Plano de Implementação por Etapas

Status em 26/11/2026: **etapas 0 a 6 implementadas na v0.1.0**. A etapa 7 é contínua, guiada pelos testes com os equipamentos reais do datacenter.

| Etapa | Conteúdo | Status |
|---|---|---|
| 0 — Fundação | Monorepo, `install.sh` idempotente (curl \| sudo bash), systemd, Apache HTTPS, chave mestra, migrações SQL, CI | ✅ |
| 1 — MVP de coleta | Auth local + sessões + CSRF + RBAC + auditoria; clientes, tipos, plataformas, templates, credenciais cifradas, ativos; fila no PostgreSQL + worker; drivers `fortios_api` (global + VDOMs) e `ssh_generic`; normalização, hash e deduplicação; histórico, diff lado a lado, download; Backup Agora (individual e em lote); teste de conexão | ✅ |
| 2 — Agendamento e retenção | Agendas cron com fuso e espalhamento; retenção global/por ativo/por VDOM com mínimo garantido e versões fixadas; expurgo automático; detecção de atraso; recuperação de jobs órfãos | ✅ |
| 3 — AD / LDAP | Configuração pela interface (LDAPS/StartTLS, CA, conta de serviço cifrada), teste de conexão, teste de login mostrando grupos e perfil, mapeamento grupo → perfil com grupos aninhados | ✅ |
| 4 — Painel NOC | Tela 1920×1080 sem rolagem, contadores, alertas em destaque, cards por cliente com matriz de status, alterações recentes, SSE em tempo real, tela cheia (botão/F), link de kiosk somente leitura para TV | ✅ |
| 5 — Backup do banco | `pg_dump` custom compactado, agenda, retenção 14 dias com rotação, histórico, Backup Agora, download auditado | ✅ |
| 6 — Provisionador PostgreSQL | Modo setup protegido por token; local (sudo restrito), remoto via SSH+sudo (pg_hba só p/ o IP da aplicação, SSL, detecção de porta), banco existente; log ao vivo; troca de banco com cópia dos dados | ✅ |
| 7 — Endurecimento | Rotação da chave mestra, mais drivers por demanda, ajustes de templates com equipamentos reais, documentação de restauração | 🔄 |

## Como foi validado

- `pytest` (normalização, diff, criptografia, LDAP, limpeza de terminal).
- Teste ponta a ponta (`backend/tests/e2e_smoke.py`) contra SSH Cisco-like simulado (com `--More--` e enable) e FortiGate multi-VDOM simulado: teste de conexão, backup, deduplicação, mudança só no VDOM certo, vínculo VDOM → cliente, diff, download, auditoria, RBAC (Somente Leitura recebe 403 com o perfil necessário), kiosk.
- `install.sh` executado via `cat install.sh | bash` num container com systemd: instalação limpa com `--with-local-db`, reexecução (atualização idempotente), instalação sem banco + assistente local pela web, provisionamento remoto via SSH com senha de sudo e cópia dos dados, SSE através do Apache.
- O container de teste usou Ubuntu 24.04 (família Debian) porque os espelhos do Debian não estavam acessíveis no ambiente de build; o alvo oficial continua sendo Debian 13.

## Decisões tomadas com o NOC

1. **Somente Leitura** pode visualizar, comparar e baixar configurações (tudo auditado). Ações que exigem mais privilégio aparecem desabilitadas com o aviso "Requer perfil Analista NOC/Administrador" e a API responde 403 informando o perfil necessário.
2. Senhas `ENC` do FortiOS são ignoradas no cálculo de mudança por padrão (configurável).
3. Licença: Apache-2.0 declarada no `pyproject.toml` (padrão proposto; confirmar antes de adicionar o arquivo LICENSE).
4. Notificações externas (e-mail/Telegram/webhook) ficam para depois da 1.0.
