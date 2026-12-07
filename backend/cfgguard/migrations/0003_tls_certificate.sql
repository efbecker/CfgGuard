-- 0003: certificado HTTPS do domínio, guardado no banco para voltar sozinho numa reinstalação.
-- Uma linha só (id = 1). A chave privada fica cifrada com a chave mestra (AES-256-GCM).

CREATE TABLE tls_certificate (
    id               smallint    PRIMARY KEY DEFAULT 1 CHECK (id = 1),
    domain           text        NOT NULL,
    cert_pem         text        NOT NULL,          -- certificado do servidor + intermediários (fullchain)
    key_enc          bytea       NOT NULL,
    key_nonce        bytea       NOT NULL,
    subject_cn       text,
    issuer_cn        text,
    sans             text[]      NOT NULL DEFAULT '{}',
    not_before       timestamptz NOT NULL,
    not_after        timestamptz NOT NULL,
    fingerprint      text        NOT NULL,          -- SHA-256 do certificado do servidor
    chain_count      int         NOT NULL,
    uploaded_by      text,
    uploaded_at      timestamptz NOT NULL DEFAULT now(),
    applied_at       timestamptz,
    apply_status     text        NOT NULL DEFAULT 'pending' CHECK (apply_status IN ('pending', 'active', 'failed')),
    apply_message    text
);
