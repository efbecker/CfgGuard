"""Driver FortiGate / FortiOS via API REST (global + VDOMs)."""
from __future__ import annotations

import re

import httpx

from .base import CollectionError, CollectResult, ConfigArtifact, DeviceContext, TestResult


def _version_tuple(v: str | None) -> tuple[int, int, int]:
    m = re.search(r"(\d+)\.(\d+)\.(\d+)", v or "")
    return tuple(int(x) for x in m.groups()) if m else (0, 0, 0)  # type: ignore[return-value]


class FortiOSApiDriver:
    name = "fortios_api"

    def _client(self, ctx: DeviceContext) -> httpx.AsyncClient:
        port = ctx.port or 443
        base = f"https://{ctx.address}:{port}" if port != 443 else f"https://{ctx.address}"
        return httpx.AsyncClient(
            base_url=base,
            headers={"Authorization": f"Bearer {ctx.credential.secret}", "Accept": "application/json"},
            verify=ctx.verify_tls,
            timeout=httpx.Timeout(ctx.template.timeout_seconds or 120, connect=ctx.connect_timeout),
        )

    async def _status(self, c: httpx.AsyncClient) -> dict:
        r = await c.get("/api/v2/monitor/system/status")
        if r.status_code == 401:
            raise CollectionError("Token de API recusado (401) — verifique o token e os trusted hosts")
        if r.status_code == 403:
            raise CollectionError("Acesso negado (403) — o perfil do admin de API precisa de leitura em sysgrp")
        r.raise_for_status()
        return r.json()

    async def _vdoms(self, c: httpx.AsyncClient) -> tuple[str, list[str]]:
        mode = "no-vdom"
        r = await c.get("/api/v2/cmdb/system/global", params={"scope": "global"})
        if r.status_code == 200:
            mode = (r.json().get("results") or {}).get("vdom-mode", "no-vdom")
        if mode == "no-vdom":
            return mode, []
        r = await c.get("/api/v2/cmdb/system/vdom", params={"scope": "global"})
        r.raise_for_status()
        names = [v["name"] for v in r.json().get("results", []) if v.get("name")]
        return mode, names

    async def _backup(self, c: httpx.AsyncClient, version: tuple, scope: str, vdom: str | None = None) -> str:
        params = {"scope": scope}
        if vdom:
            params["vdom"] = vdom
        attempts = ["post", "get"] if version >= (7, 4, 0) else ["get", "post"]
        last = None
        for method in attempts:
            if method == "post":
                body = {"destination": "file", "scope": scope}
                if vdom:
                    body["vdom"] = vdom
                r = await c.post("/api/v2/monitor/system/config/backup", json=body,
                                 params={"vdom": vdom} if vdom else None)
            else:
                r = await c.get("/api/v2/monitor/system/config/backup", params=params)
            last = r
            if r.status_code == 200 and "config " in r.text[:5000]:
                return r.text
            if r.status_code not in (400, 404, 405, 424, 500):
                break
        raise CollectionError(
            f"Backup {scope}{'/' + vdom if vdom else ''} falhou: HTTP {last.status_code if last else '?'}"
        )

    async def test_connection(self, ctx: DeviceContext) -> TestResult:
        try:
            async with self._client(ctx) as c:
                st = await self._status(c)
                mode, vdoms = await self._vdoms(c)
            host = (st.get("results") or {}).get("hostname")
            msg = f"API OK — {host or ''} FortiOS {st.get('version')} ({mode})"
            if vdoms:
                msg += f", VDOMs: {', '.join(vdoms)}"
            return TestResult(True, msg, {"version": st.get("version"), "serial": st.get("serial"), "vdoms": vdoms})
        except CollectionError as e:
            return TestResult(False, str(e))
        except httpx.HTTPError as e:
            return TestResult(False, _friendly(e))

    async def collect(self, ctx: DeviceContext) -> CollectResult:
        try:
            async with self._client(ctx) as c:
                st = await self._status(c)
                version_s = st.get("version")
                version = _version_tuple(version_s)
                mode, vdoms = await self._vdoms(c)
                ctx.note(f"FortiOS {version_s}, modo {mode}")
                full = await self._backup(c, version, "global")
                if mode == "no-vdom":
                    arts = [ConfigArtifact("device", full, os_version=version_s)]
                    return CollectResult(arts, os_version=version_s, serial_number=st.get("serial"))
                arts = [ConfigArtifact("global", full, os_version=version_s)]
                for v in vdoms:
                    try:
                        arts.append(ConfigArtifact("vdom", await self._backup(c, version, "vdom", v), v, version_s))
                        ctx.note(f"VDOM {v}: OK")
                    except CollectionError as e:
                        ctx.note(f"VDOM {v}: {e}")
                        arts.append(ConfigArtifact("vdom", "", v, version_s))  # vazio = falha deste VDOM
                return CollectResult(arts, os_version=version_s, serial_number=st.get("serial"),
                                     discovered_vdoms=vdoms)
        except httpx.HTTPError as e:
            raise CollectionError(_friendly(e)) from e


def _friendly(e: httpx.HTTPError) -> str:
    if isinstance(e, httpx.ConnectTimeout):
        return "Tempo esgotado ao conectar na API (porta HTTPS/admin)"
    if isinstance(e, httpx.ConnectError):
        msg = str(e)
        if "CERTIFICATE_VERIFY_FAILED" in msg:
            return "Certificado TLS não confiável — desative 'Validar TLS' ou instale a CA"
        return f"Falha de conexão: {msg[:200]}"
    if isinstance(e, httpx.HTTPStatusError):
        return f"HTTP {e.response.status_code} em {e.request.url.path}"
    return f"{type(e).__name__}: {e}"
