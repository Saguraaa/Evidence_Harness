import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from contracts import ErrorCode
from harness.api.routes import routes
from harness.container import Container
from harness.events.redact import RedactedJson, redact
from harness.ports import DomainError
from harness.services.recovery import recover
from harness.settings import Settings

LOCAL = {"localhost", "127.0.0.1", "::1"}


def create_app(container: Container | None = None) -> FastAPI:
    c = container or Container(Settings())

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        c.settings.data_dir.mkdir(parents=True, exist_ok=True)
        logger = logging.getLogger("harness")
        handler = logging.FileHandler(c.settings.data_dir / "harness.log", encoding="utf-8")
        handler.setFormatter(RedactedJson())
        logger.addHandler(handler)
        await c.initialize()
        await recover(c.runs)
        try:
            yield
        finally:
            await c.runs.shutdown()
            logger.removeHandler(handler)
            handler.close()

    app = FastAPI(title="EvidenceRoute Harness", version="0.1.0", lifespan=lifespan)
    app.state.container = c

    @app.middleware("http")
    async def local(request: Request, call_next) -> Response:
        try:
            host = urlsplit("//" + request.headers.get("host", "")).hostname
            origin = request.headers.get("origin")
            source = urlsplit(origin) if origin else None
        except ValueError:
            host, source = None, None
        if host not in LOCAL or (
            source and (source.hostname not in LOCAL or source.scheme not in {"http", "https"})
        ):
            return JSONResponse(
                {"code": ErrorCode.FORBIDDEN, "message": "仅允许本机访问"}, status_code=403
            )
        return await call_next(request)

    @app.exception_handler(DomainError)
    async def domain(_: Request, exc: DomainError) -> JSONResponse:
        status = {
            ErrorCode.NOT_FOUND: 404,
            ErrorCode.BAD_REQUEST: 400,
            ErrorCode.CONFLICT: 409,
            ErrorCode.CONFIG: 503,
            ErrorCode.FORBIDDEN: 403,
            ErrorCode.EXTERNAL: 502,
        }[exc.code]
        return JSONResponse({"code": exc.code, "message": redact(str(exc))}, status_code=status)

    app.include_router(routes(c))
    dist = Path(__file__).resolve().parents[1] / "web" / "dist"
    if dist.is_dir():
        app.mount("/", StaticFiles(directory=dist, html=True), name="web")
    return app


app = create_app()
