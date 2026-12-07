# CfgGuard

Portal web **interno do NOC** para backup automatizado e gestão de configurações de ativos de rede (firewalls, roteadores de borda, switches) em datacenter com centenas de dispositivos.

- Coleta via **API REST** (FortiGate/FortiOS, com **VDOMs** separados por cliente e backup **Global** independente) e via **SSH** com templates de comando por fabricante (Cisco, Juniper, MikroTik, Huawei, HPE, Aruba, Dell…).
- **Versionamento** com deduplicação por hash, **diff lado a lado**, download e versões fixadas.
- **Agendamento** cron, **Backup Agora**, workers assíncronos (dezenas de coletas simultâneas por worker).
- **Retenção** global, por ativo ou por VDOM, com expurgo automático.
- Credenciais cifradas (**AES-256-GCM**), contas locais + **Active Directory/LDAPS** com mapeamento de grupos, **auditoria**.
- **Painel NOC** para telão FullHD em tempo real, com tela cheia e link de kiosk somente leitura.
- **Dark mode** nativo.
- **Assistente web** que provisiona o PostgreSQL local ou num servidor dedicado via SSH, e **backup do próprio banco** com retenção de 14 dias.

Stack: Python 3.13 · FastAPI · asyncpg · asyncssh · httpx · ldap3 · Vue 3 + PrimeVue · PostgreSQL · Apache2 · systemd. Sem microsserviços, sem Redis, sem Docker.

## Instalação (Debian 13 Trixie ou superior)

```bash
curl -sSL https://raw.githubusercontent.com/efbecker/CfgGuard/main/install.sh | sudo bash
```

Ao final, o script mostra a URL e o **token de setup**. Abra `https://<servidor>/setup`, informe o token, escolha onde fica o PostgreSQL (local, servidor dedicado via SSH ou banco existente) e crie o administrador.

Opções úteis (depois de `sudo bash -s --`):

| Opção | Efeito |
|---|---|
| `--with-local-db` | já instala o PostgreSQL local (o assistente pula direto para a criação do admin) |
| `--domain cfgguard.noc.local` | ServerName do Apache (padrão: `hostname -f`) |
| `--cert /caminho.crt --key /caminho.key` | certificado da sua CA (padrão: o já aplicado, ou autoassinado). Também dá para enviar pela tela **Domínio & HTTPS** |
| `--workers 2 --concurrency 50` | instâncias de worker e coletas simultâneas por instância |
| `--branch v0.2.0` | instala uma tag/branch específica |

**Atualizar:** rode o mesmo comando de novo. O script atualiza o código, as dependências e o esquema do banco, e reinicia os serviços sem tocar na configuração nem nos dados.

O servidor precisa de acesso aos repositórios do Debian, ao GitHub e ao PyPI durante a instalação. Se o repositório for privado, use `--repo https://<token>@github.com/efbecker/CfgGuard.git`.

## Operação

| | |
|---|---|
| Serviços | `systemctl status cfgguard-web cfgguard-scheduler 'cfgguard-worker@*'` |
| Logs | `journalctl -u 'cfgguard-*' -f` |
| Configuração | `/etc/cfgguard/` (`cfgguard.env`, `database.env`, `master.key`) |
| Backups do banco | `/var/lib/cfgguard/db-backups/` (também pela interface, onde é possível baixar, enviar e restaurar) |
| CLI | `sudo -u cfgguard /opt/cfgguard/venv/bin/cfgguard-admin check \| migrate \| create-admin <usuário>` |

> **Guarde uma cópia de `/etc/cfgguard/master.key` em local seguro.** Ela não vai no backup do banco (por segurança), e sem ela as credenciais de um banco restaurado em outro servidor não podem ser decifradas. Se configurar senha nos backups do banco, guarde-a junto.

**Restaurar o banco:** em *Backup do banco*, use **Restaurar** numa linha do histórico ou envie um arquivo `.dump`/`.dump.enc`. O CfgGuard verifica o arquivo, faz um backup de segurança do estado atual e roda o `pg_restore` numa transação única (se falhar, nada muda). Workers e agendador reiniciam sozinhos.

### Primeiros passos no portal

1. **Credenciais**: cadastre o usuário SSH de backup e/ou o token de API do FortiGate (perfil de admin REST com leitura de `sysgrp`).
2. **Clientes**: cadastre os clientes. Eles servem só para organizar e filtrar, porque clientes não acessam o portal.
3. **Ativos**: cadastre o equipamento, escolha a plataforma e use **Testar conexão**, depois **Backup agora**.
4. FortiGate multi-VDOM: após o primeiro backup aparecem os alvos `Global` e um por VDOM. Vincule cada VDOM ao seu cliente na tela do ativo.
5. **Agendas e retenção**: ajuste a agenda padrão (diária 02:00) e a política de retenção padrão.
6. **Active Directory**: configure (prefira `ldaps://dc:636`), teste a conexão e o login e mapeie os grupos (DN completo) para Administrador, Analista NOC e Somente Leitura, ou cadastre usuários do AD um a um em **Usuários** com perfil fixo.
7. **Domínio & HTTPS**: informe o domínio e envie o certificado (PEM/CRT, de preferência o fullchain) e a chave privada sem senha. O CfgGuard valida, ativa no Apache e redireciona o HTTP para o domínio. O certificado fica no banco (chave cifrada) e volta sozinho numa reinstalação que use o mesmo banco e a mesma `master.key`.
8. **Telão do NOC**: gere um link de kiosk e abra-o na TV (tecla **F** para tela cheia).

Equipamento com SSH antigo (algoritmos legados)? Adicione a tag `legacy-ssh` ao ativo.

## Documentação

1. [Stack e arquitetura](docs/01-arquitetura.md)
2. [Modelo de dados](docs/02-modelo-de-dados.md)
3. [Estrutura do repositório e desenvolvimento](docs/03-estrutura-do-repositorio.md)
4. [Plano por etapas e status](docs/04-plano-de-implementacao.md)

API: `https://<servidor>/api/docs` (OpenAPI).
