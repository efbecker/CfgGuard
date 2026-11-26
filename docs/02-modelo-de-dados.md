# CfgGuard — Modelagem Relacional Inicial (PostgreSQL 17)

DDL completo: [`backend/cfgguard/migrations/0001_initial.sql`](../backend/cfgguard/migrations/0001_initial.sql), aplicado automaticamente pela aplicação e pelo `install.sh`. Mudanças futuras entram como `0002_*.sql`, `0003_*.sql`…

## Diagrama (entidades principais)

```
customers 1──N devices N──1 device_types
    │            │  └──N──1 platforms 1──N command_templates
    │            │  └──N──1 credentials (cifradas)
    │            │  └──N──1 schedules / retention_policies
    │            1
    │            N
    └──1──N config_targets (device | global | vdom)   ← unidade de backup
                 1
                 N
           config_versions N──1 config_blobs (sha256, texto lz4)
                 ▲
                 │ version_id
jobs 1──N job_target_results N──1 config_targets
jobs 1──1 db_backups

users 1──N user_sessions        ldap_settings (1 linha) + ldap_group_mappings
users 1──N audit_log            app_settings (chave/valor jsonb)
kiosk_tokens (TV do NOC)        provisioning_runs
```

## Tabelas

| Grupo | Tabela | Papel |
|---|---|---|
| Acesso | `users` | Contas locais (argon2id) e LDAP; perfil `admin` / `operator` / `viewer`. |
| | `user_sessions` | Sessões server-side (hash do token, CSRF, expiração). |
| | `ldap_settings`, `ldap_group_mappings` | Configuração do AD editável pela interface e mapeamento grupo → perfil. |
| | `kiosk_tokens` | Acesso somente leitura ao Painel NOC para a TV, opcionalmente restrito por CIDR. |
| Organização | `customers` | Estrutura organizacional (não é tenant). Criticidade padrão herdada pelos ativos. |
| | `device_types` | Firewall, Roteador de Borda, Switch… (tabela, não enum, para o NOC criar novos). |
| | `platforms` | Fabricante/SO e qual *driver* coleta; indica suporte a VDOM. |
| | `command_templates` | Comandos SSH customizáveis: pré-comandos, extração, regex de prompt e de limpeza. |
| Segredos | `credentials` | Senha SSH, chave privada, token de API, bind LDAP. `secret_enc` + `secret_nonce` (AES-256-GCM) + `key_version`. |
| Ativos | `devices` | Equipamento físico/lógico, método de coleta, credencial, overrides de template/agenda/retenção. |
| | `config_targets` | **O que é versionado.** Um alvo `device` por equipamento comum; no FortiGate, `global` + um `vdom` por VDOM, **cada VDOM com seu próprio `customer_id`**. Guarda o estado desnormalizado usado pelo painel. |
| Versões | `config_blobs` | Conteúdo endereçado por SHA-256, coluna comprimida com **lz4** (TOAST). Conteúdo idêntico é armazenado uma única vez. |
| | `config_versions` | Linha do tempo de cada alvo; só nasce uma versão quando o hash muda (`last_seen_at` registra confirmações sem mudança). Guarda +/- linhas para a listagem e `is_pinned` para baselines que o expurgo não apaga. |
| Execução | `jobs` | Fila **e** histórico. Índice parcial de fila, índice único que impede dois backups pendentes do mesmo ativo, `heartbeat_at` para recuperar jobs de workers mortos, `priority` para o Backup Agora furar a fila. |
| | `job_target_results` | Resultado por alvo dentro de um job (ex.: VDOM `cliente-b` falhou, demais OK → job `partial`). |
| | `schedules`, `retention_policies` | Cron com fuso e *jitter*; retenção por dias e/ou nº de versões, com mínimo garantido. |
| Banco | `db_backups` | Histórico do `pg_dump` (arquivo, tamanho, hash, status, rotação). |
| | `provisioning_runs` | Histórico do assistente de provisionamento. |
| Sistema | `app_settings` | Configurações globais (retenção padrão, limite de atraso, concorrência, backup do banco = 14 dias). |
| | `audit_log` | Ações críticas, *append-only*. |
| View | `v_target_health` | Saúde consolidada por alvo (ok, alterado, falha, **atrasado**, em execução, desabilitado), base do Painel NOC. |

## Decisões de modelagem

- **Retenção resolvida em cascata**: `config_targets.retention_policy_id` → `devices.retention_policy_id` → `app_settings['retention.default_policy_id']`. O expurgo apaga versões fora da política (respeitando `min_versions` e `is_pinned`) e depois remove `config_blobs` órfãos.
- **Normalização antes do hash**: linhas voláteis (relógio, uptime, `#conf_file_ver=`, senhas `ENC` que o FortiOS re-cifra a cada exportação, se o NOC optar) são removidas por regex do template, evitando versões “falsas”. O blob guarda o arquivo exatamente como baixado (é o que o download entrega e o que se restaura no equipamento); a chave do blob é o hash do conteúdo **normalizado**, que decide se houve mudança.
- **Crescimento controlado**: `jobs` e `audit_log` têm expurgo próprio por dias (`jobs.keep_days`, `audit.keep_days`). Se o volume crescer muito, ambas podem virar tabelas particionadas por mês sem mudar a aplicação.
- **Nada de segredo em claro**: o log dos jobs passa por um filtro que mascara senhas/tokens antes de gravar.
- **Chave mestra fora do banco**: um `pg_dump` vazado não revela credenciais. O backup da chave é responsabilidade do administrador (o painel lembra disso).
