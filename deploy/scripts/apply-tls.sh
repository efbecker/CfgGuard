#!/bin/bash
# CfgGuard — aplica o certificado HTTPS no Apache (VirtualHost 443 + redirecionamento do HTTP).
# Executado como root: pelo install.sh ou pela aplicação via sudo restrito (ver /etc/sudoers.d/cfgguard).
#
#   apply-tls.sh --staged --domain FQDN             certificado enviado pela tela Domínio & HTTPS
#                                                   (lê /var/lib/cfgguard/tls-staging/{fullchain,privkey}.pem)
#   apply-tls.sh --cert ARQ --key ARQ --domain FQDN certificado em arquivos (só root direto, usado pelo install.sh)
#   apply-tls.sh --self-signed [--domain FQDN]      volta ao certificado autoassinado
#   apply-tls.sh --reapply                          regrava a configuração com o certificado em uso (atualização)
#
# Valida o certificado e a chave, guarda os arquivos em /etc/cfgguard/tls, gera o site do Apache, roda o
# configtest e recarrega o Apache. Se algo falhar, volta a configuração anterior e sai com erro.
# O estado aplicado fica em /etc/cfgguard/tls/active.env (lido pela aplicação).
set -euo pipefail

ETC=/etc/cfgguard
TLS="$ETC/tls"
STAGING=/var/lib/cfgguard/tls-staging
SVC_USER=cfgguard
SITE=/etc/apache2/sites-available/cfgguard.conf
ACTIVE="$TLS/active.env"
SELF_CRT="$TLS/cfgguard.crt"
SELF_KEY="$TLS/cfgguard.key"
CUSTOM_CRT="$TLS/custom-fullchain.pem"
CUSTOM_KEY="$TLS/custom-privkey.pem"
APP_DIR="$(cd "$(dirname "$(readlink -f "$0")")/../.." && pwd)"
TEMPLATE="$APP_DIR/deploy/apache/cfgguard.conf.tpl"

MODE=""
DOMAIN=""
SRC_CRT=""
SRC_KEY=""

fail() { echo "ERRO: $*" >&2; exit 1; }
info() { echo "==> $*"; }

while [ $# -gt 0 ]; do
  case "$1" in
    --staged) MODE=staged; shift ;;
    --self-signed) MODE=self-signed; shift ;;
    --reapply) MODE=reapply; shift ;;
    --domain) DOMAIN="${2:-}"; shift 2 ;;
    --cert) SRC_CRT="${2:-}"; MODE=files; shift 2 ;;
    --key) SRC_KEY="${2:-}"; shift 2 ;;
    *) fail "parâmetro desconhecido: $1" ;;
  esac
done

[ "$(id -u)" -eq 0 ] || fail "precisa ser executado como root"
[ -n "$MODE" ] || fail "informe --staged, --cert/--key, --self-signed ou --reapply"
[ -r "$TEMPLATE" ] || fail "modelo do Apache não encontrado: $TEMPLATE"
command -v apache2ctl >/dev/null || fail "Apache2 não está instalado"
# Pela aplicação (sudo de um usuário comum) só vale o certificado da área de envio, nunca um caminho qualquer.
if [ -n "${SUDO_USER:-}" ] && [ "$SUDO_USER" != "root" ] && [ "$MODE" = "files" ]; then
  fail "--cert/--key só podem ser usados pelo root"
fi

valid_domain() { [[ "$1" =~ ^([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,62}$ ]] && [ "${#1}" -le 253 ]; }

if [ "$MODE" = "reapply" ]; then
  [ -r "$ACTIVE" ] || fail "nenhum certificado aplicado anteriormente ($ACTIVE)"
  PREV_MODE="$(sed -n 's/^MODE=//p' "$ACTIVE")"
  PREV_DOMAIN="$(sed -n 's/^DOMAIN=//p' "$ACTIVE")"
  if [ "$PREV_MODE" = "custom" ] && [ -r "$CUSTOM_CRT" ] && [ -r "$CUSTOM_KEY" ]; then
    MODE=reuse-custom
  else
    MODE=self-signed
  fi
  [ -n "$DOMAIN" ] || DOMAIN="$PREV_DOMAIN"
fi

if [ -z "$DOMAIN" ] && [ "$MODE" = "self-signed" ] && [ -r "$SELF_CRT" ]; then
  DOMAIN="$(openssl x509 -in "$SELF_CRT" -noout -subject -nameopt multiline 2>/dev/null | sed -nE 's/^ *commonName *= *//p')"
fi
[ -n "$DOMAIN" ] || DOMAIN="$(hostname -f 2>/dev/null || hostname)"
DOMAIN="$(echo "$DOMAIN" | tr 'A-Z' 'a-z')"
if [ "$MODE" = "self-signed" ]; then
  [[ "$DOMAIN" =~ ^[a-z0-9.-]{1,253}$ ]] || fail "nome do servidor inválido: $DOMAIN"
else
  valid_domain "$DOMAIN" || fail "domínio inválido: $DOMAIN"
fi

install -d -m 0750 -o root -g "$SVC_USER" "$TLS"

WORK="$(mktemp -d "$TLS/.apply.XXXXXX")"
trap 'rm -rf "$WORK"' EXIT

# ------------------------------------------------------------------ certificado a aplicar
case "$MODE" in
  staged|files)
    if [ "$MODE" = "staged" ]; then SRC_CRT="$STAGING/fullchain.pem"; SRC_KEY="$STAGING/privkey.pem"; fi
    [ -n "$SRC_CRT" ] && [ -n "$SRC_KEY" ] || fail "informe --cert e --key"
    for f in "$SRC_CRT" "$SRC_KEY"; do
      [ -f "$f" ] && [ ! -L "$f" ] || fail "arquivo ausente ou inválido: $f"
    done
    cat -- "$SRC_CRT" > "$WORK/fullchain.pem"
    (umask 077; cat -- "$SRC_KEY" > "$WORK/privkey.pem")
    openssl x509 -in "$WORK/fullchain.pem" -noout 2>/dev/null || fail "o certificado não é um X.509 em PEM"
    openssl pkey -in "$WORK/privkey.pem" -noout -passin pass: 2>/dev/null || fail "chave privada inválida ou protegida por senha"
    pub_crt="$(openssl x509 -in "$WORK/fullchain.pem" -noout -pubkey | openssl pkey -pubin -outform DER | sha256sum)"
    pub_key="$(openssl pkey -in "$WORK/privkey.pem" -pubout -outform DER | sha256sum)"
    [ "$pub_crt" = "$pub_key" ] || fail "a chave privada não corresponde ao certificado"
    openssl x509 -in "$WORK/fullchain.pem" -noout -checkhost "$DOMAIN" 2>/dev/null | grep -q "does match" \
      || fail "o certificado não cobre o domínio $DOMAIN"
    openssl x509 -in "$WORK/fullchain.pem" -noout -checkend 0 >/dev/null || fail "o certificado está vencido"
    CRT="$CUSTOM_CRT"; KEY="$CUSTOM_KEY"; NEW_MODE=custom
    ;;
  reuse-custom)
    CRT="$CUSTOM_CRT"; KEY="$CUSTOM_KEY"; NEW_MODE=custom
    ;;
  self-signed)
    CRT="$SELF_CRT"; KEY="$SELF_KEY"; NEW_MODE=self-signed
    if [ ! -f "$SELF_CRT" ] || [ ! -f "$SELF_KEY" ]; then
      san="DNS:$DOMAIN,DNS:localhost,IP:127.0.0.1"
      for ip in $(hostname -I 2>/dev/null); do san="$san,IP:$ip"; done
      openssl req -x509 -newkey rsa:3072 -nodes -days 3650 -subj "/CN=$DOMAIN/O=CfgGuard" \
        -addext "subjectAltName=$san" -keyout "$WORK/self.key" -out "$WORK/self.crt" >/dev/null 2>&1 \
        || fail "não foi possível gerar o certificado autoassinado"
      install -m 0600 -o root -g root "$WORK/self.key" "$SELF_KEY"
      install -m 0644 -o root -g root "$WORK/self.crt" "$SELF_CRT"
      info "certificado autoassinado gerado ($SELF_CRT)"
    fi
    ;;
esac

# ------------------------------------------------------------------ backup do estado atual (para desfazer)
for f in "$SITE" "$CUSTOM_CRT" "$CUSTOM_KEY" "$ACTIVE"; do
  if [ -e "$f" ]; then cp -a "$f" "$WORK/bak.$(basename "$f")"; fi
done
rollback() {
  for f in "$SITE" "$CUSTOM_CRT" "$CUSTOM_KEY" "$ACTIVE"; do
    if [ -e "$WORK/bak.$(basename "$f")" ]; then cp -a "$WORK/bak.$(basename "$f")" "$f"; else rm -f "$f"; fi
  done
}

# ------------------------------------------------------------------ grava arquivos e o site do Apache
if [ "$MODE" = "staged" ] || [ "$MODE" = "files" ]; then
  install -m 0644 -o root -g root "$WORK/fullchain.pem" "$CUSTOM_CRT"
  install -m 0600 -o root -g root "$WORK/privkey.pem" "$CUSTOM_KEY"
fi

if [ "$NEW_MODE" = "custom" ]; then
  sed -e "s|__SERVER_NAME__|$DOMAIN|g" -e "s|__REDIRECT_HOST__|$DOMAIN|g" \
      -e "s|__CERT_FILE__|$CRT|g" -e "s|__KEY_FILE__|$KEY|g" "$TEMPLATE" > "$WORK/site.conf"
else
  sed -e "s|__SERVER_NAME__|$DOMAIN|g" -e "s|__REDIRECT_HOST__|%{HTTP_HOST}|g" \
      -e "s|__CERT_FILE__|$CRT|g" -e "s|__KEY_FILE__|$KEY|g" "$TEMPLATE" > "$WORK/site.conf"
fi
install -m 0644 -o root -g root "$WORK/site.conf" "$SITE"

a2enmod -q ssl proxy proxy_http headers rewrite >/dev/null
a2dissite -q 000-default default-ssl >/dev/null 2>&1 || true
a2ensite -q cfgguard >/dev/null

if ! out="$(apache2ctl configtest 2>&1)"; then
  rollback
  echo "$out" >&2
  fail "configuração do Apache inválida; a configuração anterior foi mantida"
fi

fp="$(openssl x509 -in "$CRT" -noout -fingerprint -sha256 | sed 's/^.*=//')"
{
  echo "# Gerado por apply-tls.sh — não edite"
  echo "MODE=$NEW_MODE"
  echo "DOMAIN=$DOMAIN"
  echo "CERT=$CRT"
  echo "FINGERPRINT=$fp"
  echo "APPLIED_AT=$(date -u +%Y-%m-%dT%H:%M:%SZ)"
} > "$WORK/active.env"
install -m 0640 -o root -g "$SVC_USER" "$WORK/active.env" "$ACTIVE"

if [ -d /run/systemd/system ]; then
  systemctl enable --quiet apache2 || true
  if ! systemctl reload-or-restart apache2; then
    rollback
    systemctl reload-or-restart apache2 || true
    fail "o Apache não aceitou o certificado; a configuração anterior foi restaurada"
  fi
else
  apache2ctl graceful >/dev/null 2>&1 || true
fi

rm -f "$STAGING/fullchain.pem" "$STAGING/privkey.pem" 2>/dev/null || true
if [ "$NEW_MODE" = "custom" ]; then
  info "HTTPS ativo com certificado do domínio: https://$DOMAIN/"
else
  info "HTTPS ativo com certificado autoassinado: https://$DOMAIN/"
fi
echo "CFGGUARD_TLS_OK mode=$NEW_MODE domain=$DOMAIN fingerprint=$fp"
