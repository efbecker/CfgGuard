"""API FortiOS falsa (multi-VDOM). uvicorn tests.fakes.fake_fortios:app --ssl-keyfile ... --port 8443
Token: fake-token. Altere a config do VDOM cliente-b com POST /_bump."""
from __future__ import annotations

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import PlainTextResponse

app = FastAPI()
STATE = {"rev": 1, "vdoms": ["root", "cliente-a", "cliente-b"]}


def _auth(authorization: str | None):
    if authorization != "Bearer fake-token":
        raise HTTPException(401)


def _vdom_conf(v: str) -> str:
    rev = STATE["rev"] if v == "cliente-b" else 1
    return (f"#config-version=FGT60F-7.4.3-FW-build2573:opmode=0:vdom=1\n#conf_file_ver=99{rev}12345\n"
            f"config firewall address\n    edit \"net-{v}\"\n        set subnet 10.{len(v)}.0.0 255.255.0.0\n"
            f"        set comment \"rev {rev}\"\n    next\nend\n"
            f"config system admin\n    edit \"admin\"\n        set password ENC SH2{rev}abcdef\n    next\nend\n")


@app.get("/api/v2/monitor/system/status")
def status(authorization: str | None = Header(None)):
    _auth(authorization)
    return {"version": "v7.4.3", "serial": "FGT60FTK00000001", "results": {"hostname": "fw-teste"}}


@app.get("/api/v2/cmdb/system/global")
def glob(authorization: str | None = Header(None)):
    _auth(authorization)
    return {"results": {"vdom-mode": "multi-vdom", "hostname": "fw-teste"}}


@app.get("/api/v2/cmdb/system/vdom")
def vdoms(authorization: str | None = Header(None)):
    _auth(authorization)
    return {"results": [{"name": v} for v in STATE["vdoms"]]}


@app.post("/api/v2/monitor/system/config/backup")
async def backup(request: Request, authorization: str | None = Header(None)):
    _auth(authorization)
    body = await request.json()
    if body.get("scope") == "global":
        txt = "#config-version=FGT60F-7.4.3\n#conf_file_ver=1\nconfig global\nend\n" + "".join(
            f"config vdom\nedit {v}\n{_vdom_conf(v)}next\nend\n" for v in STATE["vdoms"])
        return PlainTextResponse(txt)
    return PlainTextResponse(_vdom_conf(body["vdom"]))


@app.post("/_bump")
def bump():
    STATE["rev"] += 1
    return STATE


@app.post("/_vdoms")
def set_vdoms(names: list[str]):
    STATE["vdoms"] = names
    return STATE
