"""FastAPI app factory: lifespan, middleware (request id + RED metrics + JSON logs), error envelope."""

from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from sqlalchemy import text
from sqlalchemy.exc import TimeoutError as PoolTimeout
from starlette.exceptions import HTTPException as StarletteHTTPException

from app import metrics
from app.api.v1.admin import router as admin_router
from app.api.v1.product import router as product_router
from app.api.v1.routes import router
from app.config import Settings, get_settings
from app.context import AppContext
from app.db.engine import make_engine, pool_stats
from app.errors import AppError, envelope
from app.services.redis_client import RedisGateway
from app.strategies.registry import build_strategies, temporal_table_exists

log = logging.getLogger("slotguard")
# The React app (web/) builds into app/static/dist; FastAPI serves it with an SPA fallback.
WEB_DIST = Path(__file__).parent / "static" / "dist"
NOT_BUILT = """<!doctype html><meta charset=utf-8><title>SlotGuard</title>
<body style="font:16px system-ui;max-width:640px;margin:4rem auto;padding:0 1rem">
<h1>SlotGuard API is running</h1><p>The web app has not been built in this checkout yet.
Run <code>make web</code> (needs Node 20+), then reload. Meanwhile: <a href="/docs">API docs</a> &middot;
<a href="/readyz">readiness</a> &middot; <a href="/metrics">metrics</a>.</p></body>"""


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        out = {"ts": round(record.created, 3), "level": record.levelname, "logger": record.name, "msg": record.getMessage()}
        for k in ("request_id", "route", "status", "ms"):
            if hasattr(record, k):
                out[k] = getattr(record, k)
        if record.exc_info:
            out["exc"] = self.formatException(record.exc_info)
        return json.dumps(out)


def _configure_logging(level: str) -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        _configure_logging(settings.log_level)
        engine = make_engine(settings)
        redis = RedisGateway(settings.redis_url)
        strategies = build_strategies(settings, temporal_available=await temporal_table_exists(engine))
        app.state.ctx = AppContext.build(settings, engine, redis, strategies)
        if settings.seed_demo_on_startup and settings.demo_enabled:
            from app.demo import seed

            try:
                log.info("demo seed: %s", await seed(engine, settings.site_timezone))
            except Exception:  # noqa: BLE001 - the API must still come up (e.g. migrations not run yet)
                log.exception("demo seed failed")
        metrics.DB_POOL_SIZE.set(settings.db_pool_size)
        stop = asyncio.Event()
        tasks: list[asyncio.Task] = []
        if settings.run_workers_in_api:
            from app.workers.runner import worker_tasks

            tasks = worker_tasks(settings, engine, redis, stop)
        log.info("slotguard up: strategies=%s default=%s", sorted(strategies), settings.default_strategy)
        try:
            yield
        finally:
            stop.set()
            await asyncio.gather(*tasks, return_exceptions=True)
            await redis.close()
            await engine.dispose()

    app = FastAPI(
        title="SlotGuard",
        version="1.0.0",
        summary="Contention-safe reservation engine: six concurrency-control strategies, measured head-to-head.",
        description=(
            "Invariant: **no two live bookings for the same resource may overlap**, enforced by PostgreSQL "
            "(GiST exclusion constraint on tstzrange), not by application code.\n\n"
            "Send `Idempotency-Key` on every write. `X-Strategy` overrides the strategy for benchmarking."
        ),
        lifespan=lifespan,
    )

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        rid = request.headers.get("x-request-id") or uuid.uuid4().hex
        request.state.request_id = rid
        t0 = time.perf_counter()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
        finally:
            elapsed = time.perf_counter() - t0
            route = request.scope.get("route")
            path = getattr(route, "path", "unmatched")
            metrics.HTTP_REQUESTS.labels(request.method, path, str(status)).inc()
            metrics.HTTP_LATENCY.labels(request.method, path).observe(elapsed)
            ctx = getattr(request.app.state, "ctx", None)
            if ctx is not None:
                metrics.DB_POOL_CHECKED_OUT.set(pool_stats(ctx.engine)["checked_out"])
            if status >= 500:
                log.error("request failed", extra={"request_id": rid, "route": path, "status": status, "ms": round(elapsed * 1000, 2)})
        response.headers["X-Request-ID"] = rid
        return response

    def _rid(request: Request) -> str | None:
        return getattr(request.state, "request_id", None)

    @app.exception_handler(AppError)
    async def app_error(request: Request, exc: AppError):
        return JSONResponse(envelope(exc.code, exc.message, _rid(request), exc.details), status_code=exc.status_code, headers=exc.headers)

    @app.exception_handler(PoolTimeout)
    async def pool_exhausted(request: Request, exc: PoolTimeout):
        # Backpressure: the pool is the admission budget for the database. Fail fast.
        metrics.DB_POOL_TIMEOUTS.inc()
        return JSONResponse(
            envelope("TOO_BUSY", "database connection pool exhausted, retry later", _rid(request)),
            status_code=429,
            headers={"Retry-After": "1"},
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        errors = [{"loc": list(e["loc"]), "msg": e["msg"]} for e in exc.errors()]
        return JSONResponse(envelope("VALIDATION_FAILED", "request validation failed", _rid(request), {"errors": errors}), status_code=422)

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException):
        code = {404: "NOT_FOUND", 405: "METHOD_NOT_ALLOWED"}.get(exc.status_code, "HTTP_ERROR")
        return JSONResponse(envelope(code, str(exc.detail), _rid(request)), status_code=exc.status_code)

    @app.exception_handler(Exception)
    async def unhandled(request: Request, exc: Exception):
        log.exception("unhandled error", extra={"request_id": _rid(request)})
        return JSONResponse(envelope("INTERNAL", "internal server error", _rid(request)), status_code=500)

    app.include_router(router)
    app.include_router(product_router)
    app.include_router(admin_router)

    @app.get("/healthz", tags=["ops"])
    async def healthz():
        return {"status": "ok"}

    @app.get("/readyz", tags=["ops"])
    async def readyz(request: Request):
        c: AppContext = request.app.state.ctx
        db_ok = True
        try:
            async with c.engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
        except Exception:  # noqa: BLE001
            db_ok = False
        redis_ok = await c.redis.ping()
        body = {"db": db_ok, "redis": redis_ok, "redis_breaker": c.redis.breaker.state, "pool": pool_stats(c.engine)}
        # Redis is optional for correctness -> degraded, not unready.
        return JSONResponse(body | {"status": "ready" if db_ok else "unready", "degraded": not redis_ok}, status_code=200 if db_ok else 503)

    @app.get("/metrics", include_in_schema=False)
    async def prom():
        return PlainTextResponse(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    @app.get("/{path:path}", include_in_schema=False)
    async def spa(path: str):
        """Static assets if they exist, otherwise index.html so client-side routes deep-link."""
        if path.startswith(("api/", "docs", "redoc", "openapi")):
            return JSONResponse(envelope("NOT_FOUND", f"no route /{path}", None), status_code=404)
        if path:
            candidate = (WEB_DIST / path).resolve()
            if candidate.is_file() and WEB_DIST.resolve() in candidate.parents:
                headers = {"Cache-Control": "public, max-age=31536000, immutable"} if path.startswith("assets/") else {}
                return FileResponse(candidate, headers=headers)
        index = WEB_DIST / "index.html"
        if index.is_file():
            return FileResponse(index, headers={"Cache-Control": "no-cache"})
        return HTMLResponse(NOT_BUILT)

    return app


app = create_app()
