"""Driver SSH genérico dirigido por templates de comando (asyncssh)."""
from __future__ import annotations

import asyncio
import re

import asyncssh

from .base import CollectionError, CollectResult, ConfigArtifact, DeviceContext, TestResult
from .normalize import clean_terminal

DEFAULT_PROMPT = r"[\w.\-@/:()~]+\s?[#>$%]\s*$"


class _Shell:
    def __init__(self, proc, prompt: re.Pattern, pager: re.Pattern | None, timeout: float):
        self.proc = proc
        self.prompt = prompt
        self.pager = pager
        self.timeout = timeout
        self.buf = ""
        self.last_prompt = ""

    def _last_line(self) -> str:
        tail = self.buf.rstrip("\n").rsplit("\n", 1)[-1]
        return tail

    async def read_until_prompt(self, timeout: float | None = None) -> str:
        timeout = timeout or self.timeout
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        while True:
            if self.pager is not None:
                m = self.pager.search(self.buf, max(0, len(self.buf) - 300))
                if m:
                    # remove o texto do paginador e pede a próxima página
                    self.buf = self.buf[: m.start()] + self.buf[m.end():]
                    self.proc.stdin.write(" ")
                    continue
            if self.prompt.search(self._last_line()):
                self.last_prompt = self._last_line().strip()
                out, self.buf = self.buf, ""
                return out
            remaining = deadline - loop.time()
            if remaining <= 0:
                raise CollectionError(
                    f"Tempo esgotado aguardando o prompt. Última linha recebida: {self._last_line()[-120:]!r}"
                )
            try:
                chunk = await asyncio.wait_for(self.proc.stdout.read(65536), timeout=min(remaining, 5))
            except asyncio.TimeoutError:
                continue
            if not chunk:
                raise CollectionError("Conexão encerrada pelo equipamento")
            if "\x08" in chunk:
                # aplica backspaces só sobre a última linha já recebida (eficiente para saídas grandes)
                head, _, tail = self.buf.rpartition("\n")
                self.buf = head + _ + clean_terminal(chunk, tail)
            else:
                self.buf += clean_terminal(chunk)

    async def send(self, cmd: str, timeout: float | None = None) -> str:
        self.proc.stdin.write(cmd + "\n")
        raw = await self.read_until_prompt(timeout)
        lines = raw.split("\n")
        # remove eco do comando (primeira linha que contém o comando) e o prompt final
        c = cmd.strip()
        for i in range(min(3, len(lines))):
            if c and c in lines[i]:
                lines = lines[i + 1:]
                break
        if lines:
            lines = lines[:-1]
        return "\n".join(lines)


def _connect_kwargs(ctx: DeviceContext) -> dict:
    cred = ctx.credential
    kw: dict = dict(
        host=ctx.address,
        port=ctx.port or 22,
        username=cred.username,
        known_hosts=None,
        connect_timeout=ctx.connect_timeout,
        keepalive_interval=15,
    )
    if cred.kind == "ssh_key":
        try:
            key = asyncssh.import_private_key(cred.secret, passphrase=cred.extra or None)
        except Exception as e:  # noqa: BLE001
            raise CollectionError(f"Chave privada inválida: {e}") from e
        kw.update(client_keys=[key], password=None)
    else:
        kw.update(password=cred.secret, client_keys=None)
    if ctx.options.get("legacy_algorithms"):
        kw.update(
            kex_algs=["curve25519-sha256", "ecdh-sha2-nistp256", "diffie-hellman-group14-sha256",
                      "diffie-hellman-group14-sha1", "diffie-hellman-group-exchange-sha1",
                      "diffie-hellman-group1-sha1"],
            encryption_algs=["aes128-ctr", "aes256-ctr", "aes128-gcm@openssh.com", "aes128-cbc",
                             "aes256-cbc", "3des-cbc"],
            server_host_key_algs=["ssh-ed25519", "ecdsa-sha2-nistp256", "rsa-sha2-256", "ssh-rsa"],
        )
    return kw


async def _open_shell(conn, ctx: DeviceContext) -> _Shell:
    t = ctx.template
    proc = await conn.create_process(term_type="vt100", term_size=(511, 200), encoding="utf-8",
                                     errors="replace")
    shell = _Shell(proc, re.compile(t.prompt_pattern or DEFAULT_PROMPT, re.M),
                   re.compile(t.pager_pattern) if t.pager_pattern else None, float(t.timeout_seconds))
    await shell.read_until_prompt(timeout=ctx.connect_timeout)
    if t.enable_command and shell.last_prompt.endswith(">"):
        if not ctx.credential.extra:
            raise CollectionError("O template exige enable, mas a credencial não tem senha de enable")
        proc.stdin.write(t.enable_command + "\n")
        await asyncio.sleep(1.0)
        proc.stdin.write(ctx.credential.extra + "\n")
        await shell.read_until_prompt(timeout=ctx.connect_timeout)
        ctx.note("Modo enable ativado")
    return shell


class SshGenericDriver:
    name = "ssh_generic"

    async def test_connection(self, ctx: DeviceContext) -> TestResult:
        try:
            async with asyncssh.connect(**_connect_kwargs(ctx)) as conn:
                shell = await _open_shell(conn, ctx)
                prompt = shell.last_prompt
                server = conn.get_extra_info("server_version")
                shell.proc.close()
            return TestResult(True, f"SSH OK — prompt detectado: {prompt or '(vazio)'}", {"server": server})
        except (OSError, asyncssh.Error, CollectionError, asyncio.TimeoutError) as e:
            return TestResult(False, _friendly(e))

    async def collect(self, ctx: DeviceContext) -> CollectResult:
        t = ctx.template
        if not t.commands:
            raise CollectionError("Template de comandos sem comandos de extração")
        try:
            async with asyncssh.connect(**_connect_kwargs(ctx)) as conn:
                shell = await _open_shell(conn, ctx)
                for c in t.pre_commands:
                    await shell.send(c, timeout=30)
                    ctx.note(f"pré-comando: {c}")
                parts = []
                for c in t.commands:
                    out = await shell.send(c)
                    ctx.note(f"comando: {c} → {len(out.splitlines())} linhas")
                    parts.append(out.strip("\n"))
                try:
                    shell.proc.stdin.write("exit\n")
                except Exception:  # noqa: BLE001
                    pass
                shell.proc.close()
        except CollectionError:
            raise
        except (OSError, asyncssh.Error, asyncio.TimeoutError) as e:
            raise CollectionError(_friendly(e)) from e
        content = "\n".join(parts).strip("\n") + "\n"
        if len(content.strip()) < 10:
            raise CollectionError("Saída vazia — verifique o template de comandos e o privilégio do usuário")
        return CollectResult(artifacts=[ConfigArtifact(scope="device", content=content)])


def _friendly(e: BaseException) -> str:
    if isinstance(e, asyncssh.PermissionDenied):
        return "Autenticação SSH recusada (usuário/senha/chave)"
    if isinstance(e, asyncio.TimeoutError):
        return "Tempo esgotado ao conectar via SSH"
    if isinstance(e, ConnectionRefusedError):
        return "Conexão recusada (porta SSH fechada?)"
    if isinstance(e, OSError) and e.strerror:
        return f"Erro de rede: {e.strerror}"
    return f"{type(e).__name__}: {e}"
