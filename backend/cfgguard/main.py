"""Aplicação web FastAPI. Uso: uvicorn cfgguard.main:app --host 127.0.0.1 --port 8000 --proxy-headers"""
from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse

from . import __version__, db
from .routers import admin, auth_routes, dashboard, devices, inventory, setup
from .seeds import apply_seeds
from .services import tls
from .settings import load_settings

log = logging.getLogger("cfgguard.web")


async def connect_database(app: FastAPI, dsn: str) -> None:
    pool = await db.connect(dsn, min_size=2, max_size=20)
    async with pool.acquire() as conn:
        applied = await db.migrate(conn)
        if applied:
            log.info("Migrações aplicadas: %s", applied)
        await apply_seeds(conn)
    app.state.db_error = None
    log.info("Banco de dados conectado")
    # reinstalação com o mesmo banco: traz de volta o certificado HTTPS do domínio
    app.state.tls_task = asyncio.create_task(tls.ensure_applied_on_startup())


async def _connect_loop(app: FastAPI) -> None:
    while not db.is_connected():
        s = load_settings()
        if s.db_configured:
            try:
                await connect_database(app, s.database_url)
                return
            except Exception as e:  # noqa: BLE001
                app.state.db_error = str(e)
                log.warning("Banco indisponível: %s (nova tentativa em 10s)", e)
                await db.close()
        await asyncio.sleep(10)


@asynccontextmanager
async def lifespan(app: FastAPI):
    logging.basicConfig(level=load_settings().log_level, format="%(levelname)s %(name)s: %(message)s")
    app.state.db_error = None
    task = asyncio.create_task(_connect_loop(app))
    yield
    task.cancel()
    await db.close()


app = FastAPI(title="CfgGuard", version=__version__, lifespan=lifespan, docs_url="/api/docs",
              openapi_url="/api/openapi.json", redoc_url=None)

for r in (setup.router, auth_routes.router, inventory.router, devices.router, dashboard.router, admin.router):
    app.include_router(r)


@app.get("/api/health")
async def health(request: Request):
    ok = db.is_connected()
    if ok:
        try:
            await db.pool().fetchval("SELECT 1")
        except Exception as e:  # noqa: BLE001
            ok = False
            request.app.state.db_error = str(e)
    return {"status": "ok" if ok else "degraded", "version": __version__, "db": ok,
            "db_configured": load_settings().db_configured, "db_error": request.app.state.db_error}


@app.exception_handler(RequestValidationError)
async def validation_handler(request: Request, exc: RequestValidationError):
    msgs = []
    for e in exc.errors():
        loc = ".".join(str(x) for x in e.get("loc", [])[1:])
        msgs.append(f"{loc}: {e.get('msg')}" if loc else e.get("msg"))
    return JSONResponse(status_code=422, content={"detail": {"code": "validation", "message": "; ".join(msgs)}})


# ---------------------------------------------------------------- SPA (desenvolvimento / sem Apache)
DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"
if not DIST.exists():
    DIST = load_settings().install_dir / "frontend" / "dist"


@app.get("/{path:path}", include_in_schema=False)
async def spa(path: str):
    if path.startswith("api/"):
        raise HTTPException(404, "Rota não encontrada")
    f = (DIST / path).resolve()
    if path and f.is_file() and DIST.resolve() in f.parents:
        return FileResponse(f)
    index = DIST / "index.html"
    if index.exists():
        return FileResponse(index, headers={"Cache-Control": "no-cache"})
    return JSONResponse({"detail": "Frontend não compilado"}, status_code=404)
