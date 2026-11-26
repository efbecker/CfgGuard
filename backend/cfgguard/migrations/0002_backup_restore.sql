-- 0002: indicador de segredo armazenado, backup do banco com origem/cifragem/conteúdo e restauração.

ALTER TABLE credentials ADD COLUMN secret_changed_at timestamptz;
UPDATE credentials SET secret_changed_at = coalesce(updated_at, created_at);

ALTER TABLE db_backups
    ADD COLUMN origin     text    NOT NULL DEFAULT 'scheduled'
               CHECK (origin IN ('scheduled', 'manual', 'safety', 'upload')),
    ADD COLUMN encrypted  boolean NOT NULL DEFAULT false,
    ADD COLUMN contents   jsonb,      -- contagem de registros no momento do backup
    ADD COLUMN message    text,       -- ex.: "Verificado: 412 objetos", "Restaurado em ..."
    ADD COLUMN restored_at timestamptz;
UPDATE db_backups SET origin = CASE WHEN trigger = 'manual' THEN 'manual' ELSE 'scheduled' END;

-- Agendamento amigável (a expressão cron continua sendo derivada destes campos)
INSERT INTO app_settings(key, value) VALUES
    ('dbbackup.frequency', '"daily"'), ('dbbackup.time', '"01:15"'), ('dbbackup.weekday', '0'),
    ('dbbackup.keep_count', '14')
ON CONFLICT (key) DO NOTHING;
