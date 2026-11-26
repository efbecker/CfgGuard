"""Teste ponta a ponta contra uma instância rodando (web + worker + fakes).

CFGGUARD_E2E_URL=http://127.0.0.1:8000 CFGGUARD_E2E_DSN=postgresql://... python -m tests.e2e_smoke
"""
from __future__ import annotations

import os
import sys
import time

import httpx

URL = os.environ.get("CFGGUARD_E2E_URL", "http://127.0.0.1:8000")
TOKEN = os.environ.get("CFGGUARD_E2E_SETUP_TOKEN", "setup-token-123")
DSN = os.environ.get("CFGGUARD_E2E_DSN", "postgresql://cfg:cfgpass@127.0.0.1:5499/cfg")
SSH_PORT = int(os.environ.get("CFGGUARD_E2E_SSH_PORT", "2222"))
FGT_PORT = int(os.environ.get("CFGGUARD_E2E_FGT_PORT", "8443"))

c = httpx.Client(base_url=URL, timeout=30, verify=False)


def call(method, path, **kw):
    csrf = c.cookies.get("cfgguard_csrf")
    headers = {"X-CSRF-Token": csrf} if csrf else {}
    r = c.request(method, path, headers=headers, **kw)
    if r.status_code >= 400:
        print("ERRO", method, path, r.status_code, r.text[:500])
        sys.exit(1)
    return r.json() if "json" in r.headers.get("content-type", "") else r.text


def wait_job(job_id, timeout=90):
    t0 = time.time()
    while time.time() - t0 < timeout:
        j = call("GET", f"/api/jobs/{job_id}")
        if j["status"] not in ("queued", "running"):
            return j
        time.sleep(1)
    raise SystemExit(f"job {job_id} não terminou")


st = call("GET", "/api/setup/status")
print("status:", st)
if st["needs_admin"]:
    if not st["db_connected"]:
        run = call("POST", "/api/setup/provision", json={"mode": "existing", "token": TOKEN, "dsn": DSN})
        with c.stream("GET", f"/api/setup/provision/{run['id']}/stream", params={"token": TOKEN}) as s:
            for line in s.iter_lines():
                if line.startswith("data:"):
                    print("  ", line[5:].strip()[:150])
                if line.startswith("event: done"):
                    break
        for _ in range(20):
            if call("GET", "/api/setup/status")["db_connected"]:
                break
            time.sleep(0.5)
    call("POST", "/api/setup/admin", json={"token": TOKEN, "username": "admin", "password": "admin12345!"})
else:
    call("POST", "/api/auth/login", json={"username": "admin", "password": "admin12345!"})
print("me:", call("GET", "/api/auth/me"))

types = {t["code"]: t["id"] for t in call("GET", "/api/device-types")}
plats = {f"{p['vendor']}/{p['name']}": p["id"] for p in call("GET", "/api/platforms")["items"]}
cust = call("POST", "/api/customers", json={"code": f"C{int(time.time()) % 100000}", "name": "Cliente Teste"})
cust_b = call("POST", "/api/customers", json={"code": f"B{int(time.time()) % 100000}", "name": "Cliente B"})
cred_ssh = call("POST", "/api/credentials", json={"name": f"ssh-{time.time()}", "kind": "ssh_password",
                                                   "username": "admin", "secret": "admin", "extra": "enable123"})
cred_api = call("POST", "/api/credentials", json={"name": f"api-{time.time()}", "kind": "api_token",
                                                   "secret": "fake-token"})
assert "secret" not in cred_ssh and "secret_enc" not in cred_ssh

rtr = call("POST", "/api/devices", json={
    "customer_id": cust["id"], "device_type_id": types["edge_router"], "platform_id": plats["Cisco/IOS / IOS-XE"],
    "hostname": f"rtr-{int(time.time())}", "mgmt_address": "127.0.0.1", "port": SSH_PORT,
    "collection_method": "ssh", "credential_id": cred_ssh["id"]})
fw = call("POST", "/api/devices", json={
    "customer_id": cust["id"], "device_type_id": types["firewall"], "platform_id": plats["Fortinet/FortiOS (API)"],
    "hostname": f"fw-{int(time.time())}", "mgmt_address": "127.0.0.1", "port": FGT_PORT,
    "collection_method": "api", "credential_id": cred_api["id"]})

print("teste SSH:", call("POST", f"/api/devices/{rtr['id']}/test"))
print("teste API:", call("POST", f"/api/devices/{fw['id']}/test"))

for dev in (rtr, fw):
    j = wait_job(call("POST", f"/api/devices/{dev['id']}/backup")["job_id"])
    print(f"backup {dev['hostname']}: {j['status']} {j['error_message'] or ''}")
    print("   log:", (j["log"] or "").replace("\n", " | ")[:300])
    assert j["status"] in ("success", "unchanged"), j

# segunda coleta do roteador: sem alteração (timestamps voláteis são normalizados)
j = wait_job(call("POST", f"/api/devices/{rtr['id']}/backup")["job_id"])
assert j["status"] == "unchanged", j["status"]
print("2ª coleta roteador: unchanged OK")

# FortiGate: muda VDOM cliente-b e a senha ENC
httpx.post(f"https://127.0.0.1:{FGT_PORT}/_bump", verify=False)
j = wait_job(call("POST", f"/api/devices/{fw['id']}/backup")["job_id"])
changed = {t["vdom_name"] or t["scope"]: t["changed"] for t in j["targets"]}
print("FortiGate após bump:", changed)
assert changed["cliente-b"] and not changed["cliente-a"], changed

detail = call("GET", f"/api/devices/{fw['id']}")
vb = next(t for t in detail["targets"] if t["vdom_name"] == "cliente-b")
call("PATCH", f"/api/targets/{vb['id']}", json={"customer_id": cust_b["id"]})
vers = call("GET", f"/api/targets/{vb['id']}/versions")
assert len(vers) == 2
d = call("GET", "/api/diff", params={"left": vers[1]["id"], "right": vers[0]["id"]})
print(f"diff cliente-b: +{d['added']} -{d['removed']}")
for row in d["rows"]:
    if row["t"] != "eq":
        print("   ", row)
dl = c.get(f"/api/versions/{vers[0]['id']}/download")
assert dl.status_code == 200 and "attachment" in dl.headers["content-disposition"]
print("download:", dl.headers["content-disposition"])

summ = call("GET", "/api/dashboard/summary")
print("painel:", summ["counts"], summ["queue"])
print("auditoria:", [a["action"] for a in call("GET", "/api/admin/audit", params={"limit": 12})])
print("E2E OK")
