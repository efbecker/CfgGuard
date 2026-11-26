-- CfgGuard — modelagem relacional inicial (PostgreSQL 17)
-- Migração 0001 (aplicada por cfgguard.db.migrate).

CREATE EXTENSION IF NOT EXISTS citext;

-- =========================================================================
-- Tipos enumerados
-- =========================================================================
CREATE TYPE user_role         AS ENUM ('admin', 'operator', 'viewer');
CREATE TYPE auth_source       AS ENUM ('local', 'ldap');
CREATE TYPE collection_method AS ENUM ('api', 'ssh');
CREATE TYPE credential_kind   AS ENUM ('ssh_password', 'ssh_key', 'api_token', 'ldap_bind', 'provision_ssh');
CREATE TYPE target_scope      AS ENUM ('device', 'global', 'vdom');
CREATE TYPE job_kind          AS ENUM ('device_backup', 'vdom_discovery', 'retention_purge', 'db_backup', 'db_backup_rotate');
CREATE TYPE job_status        AS ENUM ('queued', 'running', 'success', 'unchanged', 'partial', 'failed', 'timeout', 'cancelled');
CREATE TYPE job_trigger       AS ENUM ('schedule', 'manual', 'system');
CREATE TYPE health_status     AS ENUM ('unknown', 'ok', 'changed', 'failed', 'stale', 'running', 'disabled');

-- =========================================================================
-- Usuários, sessões, LDAP
-- =========================================================================
CREATE TABLE users (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    username        citext      NOT NULL UNIQUE,
    display_name    text,
    email           citext,
    auth_source     auth_source NOT NULL DEFAULT 'local',
    password_hash   text,                       -- argon2id; NULL para usuários LDAP
    ldap_dn         text,
    role            user_role   NOT NULL DEFAULT 'viewer',
    role_from_ldap  boolean     NOT NULL DEFAULT false,  -- perfil recalculado a cada login
    is_active       boolean     NOT NULL DEFAULT true,
    last_login_at   timestamptz,
    created_at      timestamptz NOT NULL DEFAULT now(),
    updated_at      timestamptz NOT NULL DEFAULT now(),
    CHECK (auth_source <> 'local' OR password_hash IS NOT NULL)
);

CREATE TABLE user_sessions (
    token_hash      bytea       PRIMARY KEY,    -- sha256 do token do cookie
    user_id         bigint      NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    csrf_token_hash bytea       NOT NULL,
    created_at      timestamptz NOT NULL DEFAULT now(),
    last_seen_at    timestamptz NOT NULL DEFAULT now(),
    expires_at      timestamptz NOT NULL,
    client_ip       inet,
    user_agent      text
);
CREATE INDEX ON user_sessions (user_id);
CREATE INDEX ON user_sessions (expires_at);

-- Token somente leitura para a TV do NOC (wall display)
CREATE TABLE kiosk_tokens (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name            text        NOT NULL,
    token_hash      bytea       NOT NULL UNIQUE,
    allowed_cidrs   cidr[],                     -- opcional: restringe por rede
    expires_at      timestamptz,
    created_by      bigint      REFERENCES users(id),
    created_at      timestamptz NOT NULL DEFAULT now(),
    revoked_at      timestamptz
);

-- =========================================================================
-- Credenciais (segredos cifrados AES-256-GCM, chave fora do banco)
-- =========================================================================
CREATE TABLE credentials (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name            text            NOT NULL UNIQUE,
    kind            credential_kind NOT NULL,
    username        text,
    secret_enc      bytea           NOT NULL,   -- senha, chave privada ou token (ciphertext||tag)
    secret_nonce    bytea           NOT NULL,   -- 12 bytes
    extra_enc       bytea,                      -- passphrase da chave / enable secret
    extra_nonce     bytea,
    key_version     smallint        NOT NULL DEFAULT 1,
    description     text,
    created_by      bigint          REFERENCES users(id),
    created_at      timestamptz     NOT NULL DEFAULT now(),
    updated_by      bigint          REFERENCES users(id),
    updated_at      timestamptz     NOT NULL DEFAULT now()
);

-- Configuração do AD/LDAP (linha única)
CREATE TABLE ldap_settings (
    id                  smallint    PRIMARY KEY DEFAULT 1 CHECK (id = 1),
    enabled             boolean     NOT NULL DEFAULT false,
    server_uris         text[]      NOT NULL DEFAULT '{}',   -- ldaps://dc1:636, ldaps://dc2:636
    use_starttls        boolean     NOT NULL DEFAULT false,
    ca_cert_pem         text,
    verify_tls          boolean     NOT NULL DEFAULT true,
    bind_credential_id  bigint      REFERENCES credentials(id),
    user_base_dn        text,
    user_filter         text        NOT NULL DEFAULT '(&(objectClass=user)(sAMAccountName={username}))',
    group_base_dn       text,
    nested_groups       boolean     NOT NULL DEFAULT true,   -- LDAP_MATCHING_RULE_IN_CHAIN
    default_role        user_role,                           -- NULL = nega acesso sem grupo mapeado
    timeout_seconds     smallint    NOT NULL DEFAULT 5,
    updated_by          bigint      REFERENCES users(id),
    updated_at          timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE ldap_group_mappings (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    group_dn        text        NOT NULL UNIQUE,
    role            user_role   NOT NULL,
    priority        smallint    NOT NULL DEFAULT 100   -- menor = vence (admin > operator > viewer)
);

-- =========================================================================
-- Organização: clientes, tipos, plataformas, templates
-- =========================================================================
CREATE TABLE customers (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    code            citext      NOT NULL UNIQUE,     -- sigla curta, ex. "ACME"
    name            text        NOT NULL,
    criticality     smallint    NOT NULL DEFAULT 3 CHECK (criticality BETWEEN 1 AND 4),
    notes           text,
    is_active       boolean     NOT NULL DEFAULT true,
    created_at      timestamptz NOT NULL DEFAULT now(),
    updated_at      timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE device_types (
    id              smallint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    code            text        NOT NULL UNIQUE,     -- firewall, edge_router, switch, load_balancer…
    name            text        NOT NULL,
    icon            text,
    sort_order      smallint    NOT NULL DEFAULT 100
);

CREATE TABLE platforms (
    id              smallint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    vendor          text        NOT NULL,            -- Fortinet, Cisco, Juniper…
    name            text        NOT NULL,            -- FortiOS, IOS-XE, JunOS…
    driver          text        NOT NULL,            -- fortios_api, ssh_generic, netmiko
    supports_vdoms  boolean     NOT NULL DEFAULT false,
    default_template_id bigint,                      -- FK adicionada abaixo
    UNIQUE (vendor, name)
);

CREATE TABLE command_templates (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name            text        NOT NULL UNIQUE,
    platform_id     smallint    REFERENCES platforms(id),
    pre_commands    text[]      NOT NULL DEFAULT '{}',   -- ex. {"terminal length 0"}
    commands        text[]      NOT NULL,                -- ex. {"show running-config"}
    prompt_pattern  text,                                -- regex do prompt
    pager_pattern   text,                                -- regex do paginador (--More--) → envia espaço
    enable_command  text,                                -- ex. "enable" (usa extra_enc como senha)
    strip_patterns  text[]      NOT NULL DEFAULT '{}',   -- regex de linhas voláteis a remover
    netmiko_device_type text,                            -- quando driver = netmiko
    timeout_seconds integer     NOT NULL DEFAULT 120,
    description     text,
    is_builtin      boolean     NOT NULL DEFAULT false,  -- veio do catálogo inicial
    updated_at      timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE platforms
    ADD FOREIGN KEY (default_template_id) REFERENCES command_templates(id);

-- =========================================================================
-- Agendas e retenção
-- =========================================================================
CREATE TABLE schedules (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name            text        NOT NULL UNIQUE,
    cron_expr       text        NOT NULL,            -- "0 2 * * *" (diário), "0 3 * * 0" (semanal)
    timezone        text        NOT NULL DEFAULT 'America/Sao_Paulo',
    jitter_seconds  integer     NOT NULL DEFAULT 300, -- espalha a carga dentro da janela
    enabled         boolean     NOT NULL DEFAULT true,
    next_run_at     timestamptz,
    last_run_at     timestamptz
);

CREATE TABLE retention_policies (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name            text        NOT NULL UNIQUE,
    keep_days       integer     CHECK (keep_days > 0),
    keep_versions   integer     CHECK (keep_versions > 0),
    min_versions    integer     NOT NULL DEFAULT 1 CHECK (min_versions >= 1), -- nunca apaga a última
    CHECK (keep_days IS NOT NULL OR keep_versions IS NOT NULL)
);

-- =========================================================================
-- Ativos e alvos de configuração (device / global / vdom)
-- =========================================================================
CREATE TABLE devices (
    id                  bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    customer_id         bigint      NOT NULL REFERENCES customers(id),
    device_type_id      smallint    NOT NULL REFERENCES device_types(id),
    platform_id         smallint    NOT NULL REFERENCES platforms(id),
    hostname            citext      NOT NULL,
    mgmt_address        text        NOT NULL,        -- IP ou FQDN
    port                integer,                     -- NULL = padrão do método (22/443)
    collection_method   collection_method NOT NULL,
    credential_id       bigint      NOT NULL REFERENCES credentials(id),
    command_template_id bigint      REFERENCES command_templates(id),  -- override do padrão da plataforma
    api_verify_tls      boolean     NOT NULL DEFAULT false,
    schedule_id         bigint      REFERENCES schedules(id),          -- NULL = agenda padrão
    retention_policy_id bigint      REFERENCES retention_policies(id), -- NULL = política global
    criticality         smallint    CHECK (criticality BETWEEN 1 AND 4), -- NULL = herda do cliente
    site                text,
    serial_number       text,
    os_version          text,                        -- preenchido pela coleta
    tags                text[]      NOT NULL DEFAULT '{}',
    enabled             boolean     NOT NULL DEFAULT true,
    notes               text,
    created_at          timestamptz NOT NULL DEFAULT now(),
    updated_at          timestamptz NOT NULL DEFAULT now(),
    UNIQUE (customer_id, hostname)
);
CREATE INDEX ON devices (customer_id);
CREATE INDEX ON devices (device_type_id);
CREATE INDEX ON devices USING gin (tags);

-- Unidade de backup/versionamento. Todo dispositivo tem 1 alvo 'device';
-- FortiGate multi-VDOM tem 'global' + N 'vdom', cada VDOM com seu cliente.
CREATE TABLE config_targets (
    id                  bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    device_id           bigint      NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
    scope               target_scope NOT NULL,
    vdom_name           text,
    customer_id         bigint      REFERENCES customers(id),   -- NULL = VDOM descoberto, ainda sem vínculo
    retention_policy_id bigint      REFERENCES retention_policies(id), -- override por VDOM
    enabled             boolean     NOT NULL DEFAULT true,
    discovered_at       timestamptz NOT NULL DEFAULT now(),
    missing_since       timestamptz,                 -- VDOM sumiu do equipamento
    -- estado desnormalizado para o Painel NOC (atualizado pelo worker)
    health              health_status NOT NULL DEFAULT 'unknown',
    last_attempt_at     timestamptz,
    last_success_at     timestamptz,
    last_change_at      timestamptz,
    last_error          text,
    consecutive_failures integer    NOT NULL DEFAULT 0,
    CHECK ((scope = 'vdom') = (vdom_name IS NOT NULL))
);
CREATE UNIQUE INDEX config_targets_uniq ON config_targets (device_id, scope, coalesce(vdom_name, ''));
CREATE INDEX ON config_targets (customer_id);
CREATE INDEX ON config_targets (health) WHERE health IN ('failed', 'stale');

-- =========================================================================
-- Versionamento com deduplicação por conteúdo
-- =========================================================================
CREATE TABLE config_blobs (
    sha256          bytea       PRIMARY KEY,         -- hash do conteúdo normalizado
    content         text        NOT NULL,
    size_bytes      integer     NOT NULL,
    line_count      integer     NOT NULL,
    created_at      timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE config_blobs ALTER COLUMN content SET COMPRESSION lz4;
ALTER TABLE config_blobs ALTER COLUMN content SET STORAGE EXTENDED;

CREATE TABLE config_versions (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    target_id       bigint      NOT NULL REFERENCES config_targets(id) ON DELETE CASCADE,
    blob_sha256     bytea       NOT NULL REFERENCES config_blobs(sha256),
    raw_sha256      bytea,                           -- hash do arquivo original (antes de normalizar)
    captured_at     timestamptz NOT NULL DEFAULT now(),  -- primeira vez que este conteúdo foi visto
    last_seen_at    timestamptz NOT NULL DEFAULT now(),  -- última coleta que confirmou o conteúdo
    job_id          bigint,                          -- job que criou a versão
    previous_id     bigint      REFERENCES config_versions(id) ON DELETE SET NULL,
    lines_added     integer,
    lines_removed   integer,
    os_version      text,
    is_pinned       boolean     NOT NULL DEFAULT false,  -- isenta do expurgo (ex.: baseline)
    comment         text
);
CREATE INDEX ON config_versions (target_id, captured_at DESC);
CREATE INDEX ON config_versions (blob_sha256);

-- =========================================================================
-- Fila de jobs + histórico de execução
-- =========================================================================
CREATE TABLE jobs (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    kind            job_kind    NOT NULL,
    status          job_status  NOT NULL DEFAULT 'queued',
    trigger         job_trigger NOT NULL,
    device_id       bigint      REFERENCES devices(id) ON DELETE CASCADE,
    schedule_id     bigint      REFERENCES schedules(id) ON DELETE SET NULL,
    requested_by    bigint      REFERENCES users(id),
    priority        smallint    NOT NULL DEFAULT 100,    -- manual = 10, fura a fila
    run_after       timestamptz NOT NULL DEFAULT now(),  -- jitter / backoff
    attempt         smallint    NOT NULL DEFAULT 0,
    max_attempts    smallint    NOT NULL DEFAULT 3,
    worker_id       text,
    heartbeat_at    timestamptz,                         -- detecta worker morto
    queued_at       timestamptz NOT NULL DEFAULT now(),
    started_at      timestamptz,
    finished_at     timestamptz,
    duration_ms     integer,
    error_message   text,
    log             text,                                -- transcript resumido (sem segredos)
    params          jsonb       NOT NULL DEFAULT '{}'
);
ALTER TABLE jobs ALTER COLUMN log SET COMPRESSION lz4;
CREATE INDEX jobs_queue_idx ON jobs (priority, run_after) WHERE status = 'queued';
CREATE INDEX ON jobs (device_id, queued_at DESC);
CREATE INDEX ON jobs (status, finished_at DESC);
-- impede dois backups pendentes do mesmo ativo
CREATE UNIQUE INDEX jobs_one_pending_per_device
    ON jobs (device_id, kind) WHERE status IN ('queued', 'running');

ALTER TABLE config_versions
    ADD FOREIGN KEY (job_id) REFERENCES jobs(id) ON DELETE SET NULL;

-- Resultado por alvo (um job de FortiGate gera global + N VDOMs)
CREATE TABLE job_target_results (
    job_id          bigint      NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    target_id       bigint      NOT NULL REFERENCES config_targets(id) ON DELETE CASCADE,
    status          job_status  NOT NULL,
    version_id      bigint      REFERENCES config_versions(id) ON DELETE SET NULL,
    changed         boolean     NOT NULL DEFAULT false,
    error_message   text,
    PRIMARY KEY (job_id, target_id)
);

-- =========================================================================
-- Backup do próprio banco
-- =========================================================================
CREATE TABLE db_backups (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    job_id          bigint      REFERENCES jobs(id) ON DELETE SET NULL,
    status          job_status  NOT NULL DEFAULT 'running',
    trigger         job_trigger NOT NULL,
    requested_by    bigint      REFERENCES users(id),
    file_name       text,                            -- cfgguard-20261126T020000Z.dump (pg_dump -Fc -Z zstd)
    size_bytes      bigint,
    sha256          bytea,
    started_at      timestamptz NOT NULL DEFAULT now(),
    finished_at     timestamptz,
    deleted_at      timestamptz,                     -- rotacionado pela retenção
    error_message   text
);
CREATE INDEX ON db_backups (started_at DESC);

-- Histórico do assistente de provisionamento (importado do arquivo de log
-- após o banco existir, pois o provisionamento roda antes dele)
CREATE TABLE provisioning_runs (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    mode            text        NOT NULL CHECK (mode IN ('local', 'remote_ssh')),
    target_host     text,
    pg_version      text,
    status          text        NOT NULL,
    started_at      timestamptz NOT NULL,
    finished_at     timestamptz,
    log             text
);

-- =========================================================================
-- Configurações globais e auditoria
-- =========================================================================
CREATE TABLE app_settings (
    key             text        PRIMARY KEY,
    value           jsonb       NOT NULL,
    updated_by      bigint      REFERENCES users(id),
    updated_at      timestamptz NOT NULL DEFAULT now()
);
-- chaves previstas:
--   retention.default_policy_id, retention.purge_cron
--   backup.default_schedule_id, backup.stale_after_hours (atraso = alerta)
--   worker.concurrency, worker.ssh_timeout_s
--   dbbackup.enabled, dbbackup.cron, dbbackup.keep_days (padrão 14)
--   audit.keep_days, jobs.keep_days, security.session_idle_minutes

CREATE TABLE audit_log (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    ts              timestamptz NOT NULL DEFAULT now(),
    user_id         bigint      REFERENCES users(id) ON DELETE SET NULL,
    username        text,                            -- cópia, sobrevive à exclusão do usuário
    action          text        NOT NULL,            -- auth.login, config.view, config.download,
                                                     -- credential.update, job.manual_backup, …
    object_type     text,
    object_id       text,
    success         boolean     NOT NULL DEFAULT true,
    client_ip       inet,
    details         jsonb       NOT NULL DEFAULT '{}'
);
CREATE INDEX ON audit_log (ts DESC);
CREATE INDEX ON audit_log (user_id, ts DESC);
CREATE INDEX ON audit_log (action, ts DESC);

-- =========================================================================
-- View de saúde consumida pelo Painel NOC
-- =========================================================================
CREATE VIEW v_target_health AS
SELECT
    t.id            AS target_id,
    d.id            AS device_id,
    d.hostname,
    t.scope,
    t.vdom_name,
    coalesce(t.customer_id, d.customer_id) AS customer_id,
    c.code          AS customer_code,
    dt.code         AS device_type,
    coalesce(d.criticality, c.criticality) AS criticality,
    CASE
        WHEN NOT d.enabled OR NOT t.enabled THEN 'disabled'::health_status
        WHEN t.health IN ('failed', 'running') THEN t.health
        WHEN t.last_success_at IS NULL THEN 'unknown'::health_status
        WHEN t.last_success_at < now() - make_interval(hours =>
             coalesce((SELECT (value #>> '{}')::int FROM app_settings
                       WHERE key = 'backup.stale_after_hours'), 26))
             THEN 'stale'::health_status
        ELSE t.health
    END             AS health,
    t.last_attempt_at,
    t.last_success_at,
    t.last_change_at,
    t.last_error,
    t.consecutive_failures
FROM config_targets t
JOIN devices d       ON d.id = t.device_id
JOIN customers c     ON c.id = coalesce(t.customer_id, d.customer_id)
JOIN device_types dt ON dt.id = d.device_type_id;
