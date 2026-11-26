#!/bin/bash
# CfgGuard — instala e configura o PostgreSQL (local ou em servidor dedicado).
# Idempotente. Executado como root (via sudo restrito no modo local, via SSH+sudo no remoto).
#
#   provision-pg.sh --db cfgguard --user cfgguard [--listen '*'] [--allow-cidr 10.0.0.5/32]
#   A senha do usuário do banco vem da variável DBPASS ou da primeira linha da entrada padrão.
set -euo pipefail

DB=cfgguard
DBUSER=cfgguard
LISTEN=localhost
ALLOW_CIDR=""

while [ $# -gt 0 ]; do
  case "$1" in
    --db) DB="$2"; shift 2 ;;
    --user) DBUSER="$2"; shift 2 ;;
    --listen) LISTEN="$2"; shift 2 ;;
    --allow-cidr) ALLOW_CIDR="$2"; shift 2 ;;
    *) echo "ERRO: parâmetro desconhecido: $1" >&2; exit 2 ;;
  esac
done

step() { echo "==> $*"; }
fail() { echo "ERRO: $*" >&2; exit 1; }

[ "$(id -u)" -eq 0 ] || fail "precisa ser executado como root"
if [ -z "${DBPASS:-}" ]; then IFS= read -r DBPASS || true; fi
[[ "$DB" =~ ^[a-z_][a-z0-9_]{0,62}$ ]] || fail "nome de banco inválido"
[[ "$DBUSER" =~ ^[a-z_][a-z0-9_]{0,62}$ ]] || fail "nome de usuário inválido"
[[ "$DBPASS" =~ ^[A-Za-z0-9_-]{16,128}$ ]] || fail "senha ausente ou fora do padrão (16+ caracteres [A-Za-z0-9_-])"
[[ "$LISTEN" =~ ^(localhost|\*|[0-9a-fA-F.:,\ ]+)$ ]] || fail "listen_addresses inválido"
if [ -n "$ALLOW_CIDR" ]; then
  [[ "$ALLOW_CIDR" =~ ^[0-9a-fA-F.:]+/[0-9]{1,3}$ ]] || fail "CIDR inválido: $ALLOW_CIDR"
fi

. /etc/os-release
step "Sistema: ${PRETTY_NAME:-desconhecido}"

export DEBIAN_FRONTEND=noninteractive
if ! dpkg -s postgresql >/dev/null 2>&1; then
  step "Instalando PostgreSQL (apt)"
  apt-get update -q
  apt-get install -y -q postgresql ssl-cert
else
  step "PostgreSQL já instalado"
fi

PGVER="$(find /etc/postgresql -mindepth 1 -maxdepth 1 -type d -printf '%f\n' | sort -V | tail -1)"
[ -n "$PGVER" ] || fail "nenhum cluster PostgreSQL encontrado em /etc/postgresql"
CONF_DIR="/etc/postgresql/$PGVER/main"
PGPORT="$(sed -nE "s/^[[:space:]]*port[[:space:]]*=[[:space:]]*([0-9]+).*/\1/p" "$CONF_DIR/postgresql.conf" | tail -1)"
PGPORT="${PGPORT:-5432}"
step "PostgreSQL $PGVER (cluster main, porta $PGPORT)"

MEM_MB=$(awk '/MemTotal/ {print int($2/1024)}' /proc/meminfo)
SB=$(( MEM_MB / 4 )); [ "$SB" -gt 4096 ] && SB=4096; [ "$SB" -lt 128 ] && SB=128
ECS=$(( MEM_MB / 2 )); [ "$ECS" -lt 256 ] && ECS=256

step "Gravando $CONF_DIR/conf.d/cfgguard.conf (shared_buffers=${SB}MB)"
mkdir -p "$CONF_DIR/conf.d"
cat > "$CONF_DIR/conf.d/cfgguard.conf" <<CONF
# Gerado pelo CfgGuard — não edite manualmente
listen_addresses = '$LISTEN'
max_connections = 150
shared_buffers = ${SB}MB
effective_cache_size = ${ECS}MB
work_mem = 16MB
maintenance_work_mem = 128MB
password_encryption = scram-sha-256
default_toast_compression = lz4
ssl = on
log_min_duration_statement = 2000
log_connections = on
CONF
chown postgres:postgres "$CONF_DIR/conf.d/cfgguard.conf"
grep -qE "^\s*include_dir\s*=\s*'conf.d'" "$CONF_DIR/postgresql.conf" || echo "include_dir = 'conf.d'" >> "$CONF_DIR/postgresql.conf"

if ! grep -qE "^\s*ssl_cert_file" "$CONF_DIR/postgresql.conf"; then
  [ -f /etc/ssl/certs/ssl-cert-snakeoil.pem ] || make-ssl-cert generate-default-snakeoil
  echo "ssl_cert_file = '/etc/ssl/certs/ssl-cert-snakeoil.pem'" >> "$CONF_DIR/conf.d/cfgguard.conf"
  echo "ssl_key_file = '/etc/ssl/private/ssl-cert-snakeoil.key'" >> "$CONF_DIR/conf.d/cfgguard.conf"
  usermod -aG ssl-cert postgres || true
fi

step "Atualizando pg_hba.conf"
HBA="$CONF_DIR/pg_hba.conf"
TMP="$(mktemp)"
{
  echo "# BEGIN cfgguard"
  echo "host    $DB    $DBUSER    127.0.0.1/32    scram-sha-256"
  echo "host    $DB    $DBUSER    ::1/128         scram-sha-256"
  if [ -n "$ALLOW_CIDR" ]; then
    echo "hostssl $DB    $DBUSER    $ALLOW_CIDR    scram-sha-256"
  fi
  echo "# END cfgguard"
  sed '/^# BEGIN cfgguard$/,/^# END cfgguard$/d' "$HBA"
} > "$TMP"
cat "$TMP" > "$HBA"; rm -f "$TMP"
chown postgres:postgres "$HBA"; chmod 640 "$HBA"

step "Reiniciando o serviço"
systemctl enable postgresql >/dev/null 2>&1 || true
if ! systemctl restart "postgresql@$PGVER-main" 2>/dev/null; then
  if command -v pg_ctlcluster >/dev/null; then pg_ctlcluster "$PGVER" main restart || pg_ctlcluster "$PGVER" main start; else systemctl restart postgresql; fi
fi
for _ in $(seq 1 30); do
  su postgres -c "pg_isready -q -p $PGPORT" && break
  sleep 1
done
su postgres -c "pg_isready -q -p $PGPORT" || fail "PostgreSQL não respondeu após reinício"

step "Criando/atualizando usuário $DBUSER e banco $DB"
su postgres -c "psql -p $PGPORT -v ON_ERROR_STOP=1 -q" <<SQL
DO \$\$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '$DBUSER') THEN
    CREATE ROLE $DBUSER LOGIN PASSWORD '$DBPASS';
  ELSE
    ALTER ROLE $DBUSER WITH LOGIN PASSWORD '$DBPASS';
  END IF;
END
\$\$;
SQL
if ! su postgres -c "psql -p $PGPORT -tAc \"SELECT 1 FROM pg_database WHERE datname='$DB'\"" | grep -q 1; then
  su postgres -c "createdb -p $PGPORT -O $DBUSER -E UTF8 $DB"
fi
su postgres -c "psql -p $PGPORT -v ON_ERROR_STOP=1 -q -d $DB -c 'ALTER SCHEMA public OWNER TO $DBUSER'"

step "Validando conexão local com o novo usuário"
VER=$(PGPASSWORD="$DBPASS" psql -h 127.0.0.1 -p "$PGPORT" -U "$DBUSER" -d "$DB" -tAc "SHOW server_version") || fail "falha ao conectar com o usuário $DBUSER"
echo "CFGGUARD_PROVISION_OK pg_port=$PGPORT pg_version=$VER"
