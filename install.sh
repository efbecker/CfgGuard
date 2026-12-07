#!/usr/bin/env bash
# CfgGuard — instalação e atualização (idempotente) para Debian 13 (Trixie) ou superior.
#
#   curl -sSL https://raw.githubusercontent.com/efbecker/CfgGuard/main/install.sh | sudo bash
#   curl -sSL .../install.sh | sudo bash -s -- --with-local-db --domain cfgguard.noc.local
#
# Opções (também aceitas como variáveis de ambiente CFGGUARD_*):
#   --repo URL            repositório Git            (CFGGUARD_REPO, padrão: https://github.com/efbecker/CfgGuard.git)
#   --branch NOME         branch ou tag               (CFGGUARD_BRANCH, padrão: main)
#   --domain FQDN         ServerName do Apache        (padrão: hostname -f)
#   --cert ARQ --key ARQ  certificado TLS próprio     (padrão: o já aplicado, ou autoassinado em /etc/cfgguard/tls)
#                         Também dá para enviar o certificado pela tela Administração → Domínio & HTTPS.
#   --with-local-db       instala o PostgreSQL local agora (senão, use o assistente web)
#   --workers N           instâncias de worker        (padrão: 1, cada uma com 50 coletas simultâneas)
#   --concurrency N       coletas simultâneas por worker (padrão: 50)
#   --skip-apache         não altera a configuração do Apache
#
# Re-executar o mesmo comando atualiza a instalação (git pull, dependências, migrações, serviços).
set -euo pipefail

main() {
  REPO="${CFGGUARD_REPO:-https://github.com/efbecker/CfgGuard.git}"
  BRANCH="${CFGGUARD_BRANCH:-main}"
  DOMAIN="${CFGGUARD_DOMAIN:-}"
  CERT="${CFGGUARD_CERT:-}"
  KEY="${CFGGUARD_KEY:-}"
  WITH_LOCAL_DB="${CFGGUARD_WITH_LOCAL_DB:-0}"
  WORKERS="${CFGGUARD_WORKERS:-1}"
  CONCURRENCY="${CFGGUARD_CONCURRENCY:-50}"
  SKIP_APACHE="${CFGGUARD_SKIP_APACHE:-0}"

  while [ $# -gt 0 ]; do
    case "$1" in
      --repo) REPO="$2"; shift 2 ;;
      --branch|--version) BRANCH="$2"; shift 2 ;;
      --domain) DOMAIN="$2"; shift 2 ;;
      --cert) CERT="$2"; shift 2 ;;
      --key) KEY="$2"; shift 2 ;;
      --with-local-db) WITH_LOCAL_DB=1; shift ;;
      --workers) WORKERS="$2"; shift 2 ;;
      --concurrency) CONCURRENCY="$2"; shift 2 ;;
      --skip-apache) SKIP_APACHE=1; shift ;;
      -h|--help) sed -n '2,21p' "$0" 2>/dev/null || true; exit 0 ;;
      *) die "opção desconhecida: $1" ;;
    esac
  done

  APP_DIR=/opt/cfgguard
  VENV="$APP_DIR/venv"
  ETC=/etc/cfgguard
  DATA=/var/lib/cfgguard
  SVC_USER=cfgguard

  [ "$(id -u)" -eq 0 ] || die "execute como root (sudo)"
  check_os
  install_packages
  create_user
  fetch_code
  setup_venv
  setup_config
  setup_sudoers
  [ "$WITH_LOCAL_DB" = "1" ] && setup_local_db
  run_migrations
  # Apache antes dos serviços: ao subir, a aplicação reaplica o certificado guardado no banco (reinstalação)
  [ "$SKIP_APACHE" = "1" ] || setup_apache
  setup_systemd
  finish
}

# ---------------------------------------------------------------------------------------------- utilidades
c_ok=$'\e[32m'; c_warn=$'\e[33m'; c_err=$'\e[31m'; c_b=$'\e[1m'; c_0=$'\e[0m'
step() { echo "${c_b}==>${c_0} $*"; }
ok()   { echo "    ${c_ok}✔${c_0} $*"; }
warn() { echo "    ${c_warn}!${c_0} $*"; }
die()  { echo "${c_err}ERRO:${c_0} $*" >&2; exit 1; }
has_systemd() { [ -d /run/systemd/system ]; }

check_os() {
  step "Verificando sistema operacional"
  [ -r /etc/os-release ] || die "não foi possível identificar o sistema"
  . /etc/os-release
  [ "${ID:-}" = "debian" ] || [[ " ${ID_LIKE:-} " == *" debian "* ]] || die "suportado apenas Debian 13+ (encontrado: ${PRETTY_NAME:-?})"
  if [ "${ID:-}" = "debian" ] && [ -n "${VERSION_ID:-}" ] && [ "${VERSION_ID%%.*}" -lt 13 ] 2>/dev/null; then
    die "requer Debian 13 (Trixie) ou superior (encontrado: $PRETTY_NAME)"
  fi
  ok "${PRETTY_NAME:-Debian}"
}

install_packages() {
  step "Instalando pacotes do sistema (apt)"
  export DEBIAN_FRONTEND=noninteractive
  local pkgs=(git ca-certificates curl openssl sudo ssl-cert python3 python3-venv postgresql-client)
  [ "$SKIP_APACHE" = "1" ] || pkgs+=(apache2)
  local missing=()
  for p in "${pkgs[@]}"; do dpkg -s "$p" >/dev/null 2>&1 || missing+=("$p"); done
  if [ ${#missing[@]} -gt 0 ]; then
    apt-get update -q
    apt-get install -y -q --no-install-recommends "${missing[@]}"
    ok "instalados: ${missing[*]}"
  else
    ok "todos os pacotes já presentes"
  fi
}

create_user() {
  step "Usuário de serviço"
  if ! id "$SVC_USER" >/dev/null 2>&1; then
    useradd --system --home-dir "$DATA" --shell /usr/sbin/nologin --user-group "$SVC_USER"
    ok "usuário $SVC_USER criado"
  else
    ok "usuário $SVC_USER já existe"
  fi
  install -d -o "$SVC_USER" -g "$SVC_USER" -m 0750 "$DATA" "$DATA/db-backups" "$DATA/provisioning"
  install -d -o "$SVC_USER" -g "$SVC_USER" -m 0700 "$DATA/tls-staging"
}

fetch_code() {
  step "Código-fonte ($REPO @ $BRANCH)"
  git config --global --add safe.directory "$APP_DIR" 2>/dev/null || true
  if [ -d "$APP_DIR/.git" ]; then
    git -C "$APP_DIR" remote set-url origin "$REPO"
    git -C "$APP_DIR" fetch --quiet --depth 1 origin "$BRANCH"
    git -C "$APP_DIR" checkout --quiet --force FETCH_HEAD
    git -C "$APP_DIR" clean -fdq -e venv
    ok "atualizado para $(git -C "$APP_DIR" rev-parse --short HEAD)"
  else
    [ -e "$APP_DIR" ] && [ -n "$(ls -A "$APP_DIR" 2>/dev/null)" ] && die "$APP_DIR existe e não é um checkout Git"
    git clone --quiet --depth 1 --branch "$BRANCH" "$REPO" "$APP_DIR" || die "falha no git clone (repositório privado? use --repo com credencial)"
    ok "clonado em $APP_DIR ($(git -C "$APP_DIR" rev-parse --short HEAD))"
  fi
  chown -R root:root "$APP_DIR"
  chmod 0755 "$APP_DIR" "$APP_DIR/deploy/scripts/provision-pg.sh" "$APP_DIR/deploy/scripts/apply-tls.sh"
  [ -f "$APP_DIR/frontend/dist/index.html" ] || die "frontend compilado ausente em $APP_DIR/frontend/dist"
}

setup_venv() {
  step "Ambiente Python (virtualenv)"
  if [ ! -x "$VENV/bin/python" ]; then
    python3 -m venv "$VENV"
    ok "virtualenv criado em $VENV"
  fi
  "$VENV/bin/pip" install --quiet --upgrade pip
  "$VENV/bin/pip" install --quiet --upgrade "$APP_DIR/backend"
  ok "cfgguard $("$VENV/bin/python" -c 'import cfgguard; print(cfgguard.__version__)') instalado"
}

setup_config() {
  step "Configuração em $ETC"
  install -d -o root -g "$SVC_USER" -m 0750 "$ETC"
  if [ ! -f "$ETC/cfgguard.env" ]; then
    cat > "$ETC/cfgguard.env" <<EOF
# CfgGuard — configuração principal (o DSN do banco fica em database.env)
CFGGUARD_WORKER_CONCURRENCY=$CONCURRENCY
CFGGUARD_SESSION_IDLE_MINUTES=480
CFGGUARD_LOG_LEVEL=INFO
EOF
    ok "cfgguard.env criado"
  else
    sed -i "s/^CFGGUARD_WORKER_CONCURRENCY=.*/CFGGUARD_WORKER_CONCURRENCY=$CONCURRENCY/" "$ETC/cfgguard.env"
  fi
  chown root:"$SVC_USER" "$ETC/cfgguard.env"; chmod 0640 "$ETC/cfgguard.env"

  if [ ! -f "$ETC/master.key" ]; then
    (umask 077; head -c 32 /dev/urandom | base64 > "$ETC/master.key")
    ok "chave mestra AES-256 gerada — FAÇA BACKUP de $ETC/master.key"
  fi
  chown "$SVC_USER:$SVC_USER" "$ETC/master.key"; chmod 0400 "$ETC/master.key"

  [ -f "$ETC/database.env" ] || : > "$ETC/database.env"
  chown "$SVC_USER:$SVC_USER" "$ETC/database.env"; chmod 0600 "$ETC/database.env"

  if [ ! -s "$ETC/setup.token" ]; then
    (umask 027; openssl rand -hex 16 > "$ETC/setup.token")
  fi
  chown root:"$SVC_USER" "$ETC/setup.token"; chmod 0640 "$ETC/setup.token"
}

setup_sudoers() {
  step "Permissão restrita para o provisionamento local do PostgreSQL"
  local tmp; tmp="$(mktemp)"
  cp "$APP_DIR/deploy/sudoers/cfgguard" "$tmp"
  if visudo -cqf "$tmp"; then
    install -o root -g root -m 0440 "$tmp" /etc/sudoers.d/cfgguard
    ok "/etc/sudoers.d/cfgguard"
  else
    warn "sudoers inválido; assistente local desabilitado"
  fi
  rm -f "$tmp"
}

db_configured() { grep -q '^CFGGUARD_DATABASE_URL=.\+' "$ETC/database.env" 2>/dev/null; }

setup_local_db() {
  step "PostgreSQL local"
  if db_configured; then
    ok "banco já configurado em $ETC/database.env (nada a fazer)"
    return
  fi
  local pw; pw="$(openssl rand -base64 33 | tr -dc 'A-Za-z0-9' | head -c 32)"
  local out; out="$(DBPASS="$pw" "$APP_DIR/deploy/scripts/provision-pg.sh" --db cfgguard --user cfgguard 2>&1)" || { echo "$out" | sed 's/^/    /'; die "falha ao provisionar o PostgreSQL local"; }
  echo "$out" | sed 's/^/    /'
  local port; port="$(echo "$out" | sed -nE 's/.*CFGGUARD_PROVISION_OK pg_port=([0-9]+).*/\1/p')"
  printf '# Gerado pelo install.sh\nCFGGUARD_DATABASE_URL=postgresql://cfgguard:%s@127.0.0.1:%s/cfgguard\n' "$pw" "${port:-5432}" > "$ETC/database.env"
  chown "$SVC_USER:$SVC_USER" "$ETC/database.env"; chmod 0600 "$ETC/database.env"
  ok "banco local criado e configurado"
}

run_migrations() {
  if db_configured; then
    step "Migrações do banco"
    if sudo -u "$SVC_USER" "$VENV/bin/cfgguard-admin" migrate | sed 's/^/    /'; then
      ok "esquema atualizado"
    else
      warn "não foi possível migrar agora (banco indisponível?); a aplicação tentará na inicialização"
    fi
  fi
}

setup_systemd() {
  step "Serviços systemd"
  install -m 0644 "$APP_DIR"/deploy/systemd/cfgguard-web.service "$APP_DIR"/deploy/systemd/cfgguard-scheduler.service \
    "$APP_DIR"/deploy/systemd/cfgguard-worker@.service /etc/systemd/system/
  if ! has_systemd; then
    warn "systemd não está ativo (container?); serviços instalados mas não iniciados"
    return
  fi
  systemctl daemon-reload
  local units=(cfgguard-web.service cfgguard-scheduler.service)
  for i in $(seq 1 "$WORKERS"); do units+=("cfgguard-worker@$i.service"); done
  # desativa workers excedentes de instalações anteriores
  for u in $(systemctl list-units --all --plain --no-legend 'cfgguard-worker@*' | awk '{print $1}'); do
    local n="${u#cfgguard-worker@}"; n="${n%.service}"
    if [ "$n" -gt "$WORKERS" ] 2>/dev/null; then systemctl disable --now "$u" >/dev/null 2>&1 || true; fi
  done
  systemctl enable --quiet "${units[@]}"
  systemctl restart "${units[@]}"
  ok "ativos: ${units[*]}"
}

setup_apache() {
  step "Apache2 (VirtualHost HTTPS + proxy reverso)"
  local script="$APP_DIR/deploy/scripts/apply-tls.sh" active="$ETC/tls/active.env" out
  local args=()
  if [ -n "$CERT" ] || [ -n "$KEY" ]; then
    [ -r "$CERT" ] && [ -r "$KEY" ] || die "certificado/chave TLS não encontrados: $CERT / $KEY"
    [ -n "$DOMAIN" ] || DOMAIN="$(hostname -f 2>/dev/null || hostname)"
    args=(--cert "$CERT" --key "$KEY" --domain "$DOMAIN")
  elif [ -r "$active" ]; then
    # atualização: mantém o certificado em uso (inclusive o enviado pela tela Domínio & HTTPS)
    args=(--reapply)
    [ -n "$DOMAIN" ] && args+=(--domain "$DOMAIN")
  else
    local prev_crt prev_key
    prev_crt="$(sed -nE 's/^[[:space:]]*SSLCertificateFile[[:space:]]+//p' /etc/apache2/sites-available/cfgguard.conf 2>/dev/null | head -1)"
    prev_key="$(sed -nE 's/^[[:space:]]*SSLCertificateKeyFile[[:space:]]+//p' /etc/apache2/sites-available/cfgguard.conf 2>/dev/null | head -1)"
    if [ -n "$prev_crt" ] && [ "$prev_crt" != "$ETC/tls/cfgguard.crt" ] && [ -r "$prev_crt" ] && [ -r "$prev_key" ]; then
      # instalação antiga feita com --cert/--key: continua com o mesmo certificado
      [ -n "$DOMAIN" ] || DOMAIN="$(sed -nE 's/^[[:space:]]*ServerName[[:space:]]+//p' /etc/apache2/sites-available/cfgguard.conf | head -1)"
      args=(--cert "$prev_crt" --key "$prev_key" --domain "$DOMAIN")
    else
      [ -n "$DOMAIN" ] || DOMAIN="$(hostname -f 2>/dev/null || hostname)"
      args=(--self-signed --domain "$DOMAIN")
    fi
  fi
  out="$("$script" "${args[@]}" 2>&1)" || { echo "$out" | sed 's/^/    /'; die "não foi possível configurar o HTTPS no Apache"; }
  DOMAIN="$(echo "$out" | sed -nE 's/.*CFGGUARD_TLS_OK .*domain=([^ ]+).*/\1/p')"
  if echo "$out" | grep -q "mode=custom"; then
    ok "https://$DOMAIN/ (certificado do domínio)"
  else
    ok "https://$DOMAIN/ (autoassinado: envie o certificado do domínio em Administração → Domínio & HTTPS)"
  fi
}

finish() {
  local url="https://${DOMAIN:-$(hostname -f 2>/dev/null || hostname)}/"
  local needs_setup="true"
  if has_systemd; then
    for _ in $(seq 1 30); do
      local st; st="$(curl -fsS http://127.0.0.1:8000/api/setup/status 2>/dev/null || true)"
      if [ -n "$st" ]; then
        if echo "$st" | grep -q '"needs_admin":false'; then needs_setup="false"; fi
        if echo "$st" | grep -q '"db_configured":false' || echo "$st" | grep -q '"db_connected":true'; then break; fi
      fi
      sleep 1
    done
  fi
  echo
  echo "${c_ok}${c_b}CfgGuard instalado/atualizado com sucesso.${c_0}"
  echo "  Acesso:        $url"
  if [ "$needs_setup" = "true" ]; then
    echo "  Primeiro acesso: abra ${url}setup e informe o token abaixo."
    echo "  Token de setup:  ${c_b}$(cat "$ETC/setup.token")${c_0}"
  fi
  echo "  Logs:          journalctl -u 'cfgguard-*' -f"
  echo "  Chave mestra:  $ETC/master.key  (guarde uma cópia segura!)"
}

main "$@"
