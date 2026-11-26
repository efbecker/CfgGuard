"""Servidor SSH falso que imita um Cisco IOS (prompt, paginação, enable).

python -m tests.fakes.fake_ssh --port 2222 --count 1    (count>1 abre portas sequenciais p/ teste de carga)
Usuário: admin / senha: admin  (enable: enable123). Altere a config com SIGUSR1 (muda o hostname do banner).
"""
from __future__ import annotations

import argparse
import asyncio
import random

import asyncssh

STATE = {"rev": 1}


def running_config(host: str) -> str:
    lines = ["Building configuration...", "", f"Current configuration : {random.randint(1000, 9999)} bytes", "!",
             f"! Last configuration change at {random.randint(0, 23)}:00:00 UTC", "version 17.9",
             f"hostname {host}", "!"]
    for i in range(1, 120):
        lines += [f"interface GigabitEthernet0/{i}", f" description link-{i}-rev{STATE['rev'] if i == 7 else 1}",
                  " no shutdown", "!"]
    lines += ["ip route 0.0.0.0 0.0.0.0 192.0.2.1", "end"]
    return "\r\n".join(lines)


async def handle(process: asyncssh.SSHServerProcess, host: str) -> None:
    paging = True
    enabled = False

    def prompt():
        return f"{host}{'#' if enabled else '>'}"

    process.stdout.write(f"\r\n*** Equipamento de teste {host} ***\r\n{prompt()}")
    buf = ""
    while True:
        try:
            data = await process.stdin.read(1)
        except (asyncssh.BreakReceived, asyncssh.TerminalSizeChanged):
            continue
        if not data:
            break
        if data not in "\r\n":
            buf += data
            process.stdout.write(data)  # eco
            continue
        cmd, buf = buf.strip(), ""
        process.stdout.write("\r\n")
        if cmd == "enable":
            process.stdout.write("Password: ")
            pw = (await process.stdin.readline()).strip()
            process.stdout.write("\r\n")
            enabled = pw == "enable123"
            if not enabled:
                process.stdout.write("% Access denied\r\n")
        elif cmd == "terminal length 0":
            paging = False
        elif cmd.startswith("terminal width"):
            pass
        elif cmd == "show running-config":
            if not enabled:
                process.stdout.write("% Invalid input detected at '^' marker.\r\n")
            else:
                out = running_config(host).split("\r\n")
                for i in range(0, len(out), 24):
                    process.stdout.write("\r\n".join(out[i:i + 24]) + "\r\n")
                    if paging and i + 24 < len(out):
                        process.stdout.write(" --More-- ")
                        await process.stdin.read(1)
                        process.stdout.write("\b" * 10 + " " * 10 + "\b" * 10)
        elif cmd in ("exit", "quit"):
            break
        elif cmd:
            process.stdout.write("% Unknown command\r\n")
        process.stdout.write(prompt())
    process.exit(0)


class Server(asyncssh.SSHServer):
    def begin_auth(self, username):
        return True

    def password_auth_supported(self):
        return True

    def validate_password(self, username, password):
        return username == "admin" and password == "admin"


async def main(port: int, count: int) -> None:
    key = asyncssh.generate_private_key("ssh-ed25519")
    for i in range(count):
        host = f"rtr-teste-{i + 1:03d}"
        await asyncssh.create_server(Server, "127.0.0.1", port + i, server_host_keys=[key],
                                     process_factory=lambda p, h=host: handle(p, h), encoding="utf-8",
                                     line_editor=False)
    print(f"fake ssh em 127.0.0.1:{port}..{port + count - 1}", flush=True)
    loop = asyncio.get_running_loop()
    import signal

    loop.add_signal_handler(signal.SIGUSR1, lambda: STATE.__setitem__("rev", STATE["rev"] + 1))
    await asyncio.Event().wait()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=2222)
    ap.add_argument("--count", type=int, default=1)
    a = ap.parse_args()
    asyncio.run(main(a.port, a.count))
