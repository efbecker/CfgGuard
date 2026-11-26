# CfgGuard

Portal web interno do NOC para **backup automatizado e gestão de configurações** de ativos de rede (firewalls, roteadores de borda, switches), com suporte nativo a FortiGate/VDOMs, versionamento com diff lado a lado, retenção, AD/LDAP e Painel NOC para telão.

> Status: fase de design. Ainda não há código da aplicação.

## Documentação de design

1. [Stack e arquitetura](docs/01-arquitetura.md)
2. [Modelagem relacional PostgreSQL](docs/02-modelo-de-dados.md) — DDL em [`docs/schema/initial.sql`](docs/schema/initial.sql)
3. [Estrutura do repositório](docs/03-estrutura-do-repositorio.md)
4. [Plano de implementação por etapas](docs/04-plano-de-implementacao.md)

## Stack (resumo)

Python 3.13 + FastAPI + SQLAlchemy/asyncpg · Scrapli/Netmiko + httpx para coleta · fila de jobs no próprio PostgreSQL · Vue 3 + PrimeVue + Tailwind · PostgreSQL 17 · Apache2 + systemd · Debian 13.
