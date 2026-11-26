# CfgGuard — Plano de Implementação por Etapas

Status em 26/11/2026: **etapas 0 a 6 implementadas na v0.1.0**. A etapa 7 é contínua, guiada pelos testes com os equipamentos reais do datacenter.

| Etapa | Conteúdo | Status |
|---|---|---|
| 0 — Fundação | Monorepo, `install.sh` idempotente (curl \| sudo bash), systemd, Apache HTTPS, chave mestra, migrações SQL, CI | ✅ |
| 1 — MVP de coleta | Auth local + sessões + CSRF + RBAC + auditoria; clientes, tipos, plataformas, templates, credenciais cifradas, ativos; fila no PostgreSQL + worker; drivers `fortios_api` (global + VDOMs) e `ssh_generic`; normalização, hash e deduplicação; histórico, diff lado a lado, download; Backup Agora (individual e em lote); teste de conexão | ✅ |
| 2 — Agendamento e retenção | Agendas cron com fuso e espalhamento; retenção global/por ativo/por VDOM com mínimo garantido e versões fixadas; expurgo automático; detecção de atraso; recuperação de jobs órfãos | ✅ |
| 3 — AD / LDAP | Configuração pela interface (LDAPS/StartTLS, CA, conta de serviço cifrada), teste de conexão, teste de login mostrando grupos e perfil, mapeamento grupo → perfil com grupos aninhados | ✅ |
| 4 — Painel NOC | Tela 1920×1080 sem rolagem, contadores, alertas em destaque, cards por cliente com matriz de status, alterações recentes, SSE em tempo real, tela cheia (botão/F), link de kiosk somente leitura para TV | ✅ |
| 5 — Backup do banco | `pg_dump` custom compactado e verificado, agenda (frequência + horário), retenção pelos últimos N backups (padrão 14), senha opcional (AES-256-GCM, chave por scrypt), histórico com contagem de registros, Backup Agora, download, exclusão, envio de arquivo e restauração (backup de segurança automático antes, `pg_restore` em transação única) | ✅ |
| 6 — Provisionador PostgreSQL | Modo setup protegido por token; local (sudo restrito), remoto via SSH+sudo (pg_hba só p/ o IP da aplicação, SSL, detecção de porta), banco existente; log ao vivo; troca de banco com cópia dos dados | ✅ |
| 7 — Endurecimento | Rotação da chave mestra, mais drivers por demanda, ajustes de templates com equipamentos reais, documentação de restauração | 🔄 |

## Como foi validado

- `pytest` (normalização, diff, criptografia, LDAP, limpeza de terminal).
- Teste ponta a ponta (`backend/tests/e2e_smoke.py`) contra SSH Cisco-like simulado (com `--More--` e enable) e FortiGate multi-VDOM simulado: teste de conexão, backup, deduplicação, mudança só no VDOM certo, vínculo VDOM → cliente, diff, download, auditoria, RBAC (Somente Leitura recebe 403 com o perfil necessário), kiosk.
- `install.sh` executado via `cat install.sh | bash` num container com systemd: instalação limpa com `--with-local-db`, reexecução (atualização idempotente), instalação sem banco + assistente local pela web, provisionamento remoto via SSH com senha de sudo e cópia dos dados, SSE através do Apache.
- O container de teste usou Ubuntu 24.04 (família Debian) porque os espelhos do Debian não estavam acessíveis no ambiente de build; o alvo oficial continua sendo Debian 13.

## Ajustes após os primeiros testes (26/11)

- Código do cliente gerado a partir do nome (editável; o servidor garante que é único).
- Credenciais mostram que o segredo está armazenado e quando foi alterado (ele nunca volta para a tela).
- No cadastro do ativo dá para escolher uma credencial existente ou criar uma nova ali mesmo ("+ Nova"), que fica reutilizável pelos outros ativos.
- Teste de conexão SSH em etapas, com mensagem específica para cada falha: sem resposta TCP (rede/firewall/ACL), conexão recusada, sem banner SSH, algoritmos incompatíveis, handshake lento, autenticação recusada, credencial sem senha e prompt não reconhecido.
- Usuários do AD podem ser cadastrados em Usuários (origem Active Directory, busca no AD sem senha), com perfil fixo ou definido pelos grupos; a tela do AD avisa quando nenhum grupo está mapeado, lista os grupos reais de um usuário com botão para mapear e alerta sobre LDAP sem criptografia. Um AD fora do ar não trava mais o login (cada servidor é tentado uma vez).
- Tela de backup do banco refeita, com a seção "Conteúdo do banco agora" (contagem direta no PostgreSQL) para conferir o que está gravado.

## Decisões tomadas com o NOC

1. **Somente Leitura** pode visualizar, comparar e baixar configurações (tudo auditado). Ações que exigem mais privilégio aparecem desabilitadas com o aviso "Requer perfil Analista NOC/Administrador" e a API responde 403 informando o perfil necessário.
2. Senhas `ENC` do FortiOS são ignoradas no cálculo de mudança por padrão (configurável).
3. Licença: Apache-2.0 declarada no `pyproject.toml` (padrão proposto; confirmar antes de adicionar o arquivo LICENSE).
4. Notificações externas (e-mail/Telegram/webhook) ficam para depois da 1.0.
