# CfgGuard — gerado por deploy/scripts/apply-tls.sh (install.sh e tela Domínio & HTTPS).
# Edições manuais são sobrescritas na próxima atualização ou troca de certificado.
<VirtualHost *:80>
    ServerName __SERVER_NAME__
    RewriteEngine On
    # com certificado de domínio, todo acesso HTTP vai para o domínio; o HTTPS por IP continua respondendo
    # (com alerta do navegador) para não perder o acesso se o DNS ainda não estiver certo
    RewriteRule ^ https://__REDIRECT_HOST__%{REQUEST_URI} [R=301,L]
</VirtualHost>

<VirtualHost *:443>
    ServerName __SERVER_NAME__
    DocumentRoot /opt/cfgguard/frontend/dist

    SSLEngine on
    SSLCertificateFile __CERT_FILE__
    SSLCertificateKeyFile __KEY_FILE__
    SSLProtocol all -SSLv3 -TLSv1 -TLSv1.1
    SSLHonorCipherOrder off

    <Directory /opt/cfgguard/frontend/dist>
        Options -Indexes +FollowSymLinks
        AllowOverride None
        Require all granted
        FallbackResource /index.html
    </Directory>
    <LocationMatch "^/assets/">
        Header set Cache-Control "public, max-age=31536000, immutable"
    </LocationMatch>
    <Files "index.html">
        Header set Cache-Control "no-cache"
    </Files>

    # API (FastAPI em 127.0.0.1:8000). SSE precisa de flush imediato e sem compressão.
    ProxyPreserveHost On
    ProxyTimeout 3600
    # envio de backup do banco para restauração (sem limite de tamanho só nessa rota)
    <Location "/api/admin/db-backups/upload">
        LimitRequestBody 0
    </Location>
    RequestHeader set X-Forwarded-Proto "https"
    SetEnvIf Request_URI "^/api/(events|setup/provision/[^/]+/stream)" no-gzip=1
    ProxyPass        /api/events http://127.0.0.1:8000/api/events flushpackets=on
    ProxyPassReverse /api/events http://127.0.0.1:8000/api/events
    ProxyPassMatch   "^/(api/setup/provision/[^/]+/stream)$" "http://127.0.0.1:8000/$1" flushpackets=on
    ProxyPass        /api/ http://127.0.0.1:8000/api/
    ProxyPassReverse /api/ http://127.0.0.1:8000/api/

    Header always set X-Frame-Options "DENY"
    Header always set X-Content-Type-Options "nosniff"
    Header always set Referrer-Policy "same-origin"
    Header always set Strict-Transport-Security "max-age=31536000"
    Header always set Content-Security-Policy "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self' data:; connect-src 'self'; frame-ancestors 'none'"
    Header always unset X-Powered-By

    ErrorLog ${APACHE_LOG_DIR}/cfgguard_error.log
    CustomLog ${APACHE_LOG_DIR}/cfgguard_access.log combined
</VirtualHost>
