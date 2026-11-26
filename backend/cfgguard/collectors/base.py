from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol


class CollectionError(Exception):
    """Erro de coleta com mensagem amigável para o analista."""


@dataclass
class Credential:
    kind: str
    username: str | None
    secret: str
    extra: str | None = None  # passphrase da chave ou senha de enable


@dataclass
class Template:
    pre_commands: list[str] = field(default_factory=list)
    commands: list[str] = field(default_factory=list)
    prompt_pattern: str | None = None
    pager_pattern: str | None = None
    enable_command: str | None = None
    strip_patterns: list[str] = field(default_factory=list)
    timeout_seconds: int = 120


@dataclass
class DeviceContext:
    device_id: int
    hostname: str
    address: str
    port: int | None
    method: str
    credential: Credential
    template: Template
    verify_tls: bool = False
    connect_timeout: int = 30
    options: dict = field(default_factory=dict)
    log: list[str] = field(default_factory=list)

    def note(self, msg: str) -> None:
        self.log.append(msg)


@dataclass
class ConfigArtifact:
    scope: str                 # device | global | vdom
    content: str
    vdom_name: str | None = None
    os_version: str | None = None


@dataclass
class CollectResult:
    artifacts: list[ConfigArtifact]
    os_version: str | None = None
    serial_number: str | None = None
    discovered_vdoms: list[str] | None = None  # None = equipamento sem VDOM


@dataclass
class TestResult:
    ok: bool
    message: str
    details: dict = field(default_factory=dict)


class CollectorDriver(Protocol):
    name: str

    async def test_connection(self, ctx: DeviceContext) -> TestResult: ...

    async def collect(self, ctx: DeviceContext) -> CollectResult: ...
