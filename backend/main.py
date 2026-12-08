"""FastAPI 应用工厂。

部署方式（可部署性）：
    uvicorn backend.main:app --host 0.0.0.0 --port 8000
或：
    ./run.sh

设计要点：
- 组合根在启动时一次性装配，路由仅依赖 Container；
- 生命周期钩子启动/停止后台队列，优雅关闭；
- 统一错误信封、请求 ID、访问日志与指标。
"""

from __future__ import annotations

import logging
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

from .api import feedback, jobs, search, system, ui, videos
from .config import Settings
from .container import build_container
from .core.errors import AppError
from .core.logging import configure_logging, new_request_id, request_id_var
from .core.metrics import metrics
from .core.security import SecurityHeadersMiddleware
from .domain.schemas import HealthOut

logger = logging.getLogger(__name__)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    configure_logging(settings.log_level)
    container = build_container(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        logger.info("starting %s v%s", settings.app_name, settings.version)
        container.queue.start()
        try:
            container.index.ensure_loaded()
        except Exception:
            logger.exception("index initialization failed; service will self-heal on demand")
        yield
        logger.info("shutting down")
        container.queue.stop()

    app = FastAPI(
        title=f"{settings.app_name} API",
        version=settings.version,
        description=(
            "本地 OpenCLIP 图文特征、视频级初筛与帧级精排。"
            "预训练权重由操作者提前准备，不接入付费 API，不自动下载模型。"
        ),
        lifespan=lifespan,
        openapi_url="/api/openapi.json",
        docs_url="/api/docs",
        redoc_url=None,
    )
    app.state.container = container

    # ------------------------------------------------------------ 中间件
    @app.middleware("http")
    async def request_context(request: Request, call_next):
        request_id = request.headers.get("x-request-id") or new_request_id()
        token = request_id_var.set(request_id)
        started = time.perf_counter()
        try:
            response = await call_next(request)
        finally:
            request_id_var.reset(token)
        duration_ms = (time.perf_counter() - started) * 1000
        response.headers["X-Request-ID"] = request_id
        metrics.observe("http_request_seconds", duration_ms / 1000.0)
        metrics.incr("http_requests_total")
        if request.url.path.startswith("/api/"):
            logger.info(
                "http request",
                extra={
                    "path": request.url.path,
                    "status": response.status_code,
                    "duration_ms": round(duration_ms, 1),
                },
            )
        return response

    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(GZipMiddleware, minimum_size=1024)
    if settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=list(settings.cors_origins),
            allow_methods=["GET", "POST", "DELETE"],
            allow_headers=["Content-Type", "X-API-Key", "X-Request-ID"],
            max_age=600,
        )

    # ------------------------------------------------------------ 错误处理
    @app.exception_handler(AppError)
    async def handle_app_error(request: Request, exc: AppError):
        headers = {}
        if exc.code == "rate_limited":
            headers["Retry-After"] = str(int(exc.details.get("retry_after", 1)))
        return JSONResponse(status_code=exc.status_code, content=exc.to_dict(), headers=headers)

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(request: Request, exc: RequestValidationError):
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": "validation_error",
                    "message": "请求参数不合法",
                    "details": {"errors": exc.errors()[:5]},
                }
            },
        )

    @app.exception_handler(Exception)
    async def handle_unexpected(request: Request, exc: Exception):
        logger.exception("unhandled error")
        return JSONResponse(
            status_code=500,
            content={"error": {"code": "internal_error", "message": "服务内部错误，请稍后重试"}},
        )

    # ------------------------------------------------------------ 路由
    app.include_router(search.router)
    app.include_router(videos.router)
    app.include_router(jobs.router)
    app.include_router(feedback.router)
    app.include_router(system.router)
    if settings.serve_ui:
        app.include_router(ui.router)

    # ------------------------------------------------------------ 探针与指标
    @app.get("/health/live", tags=["health"])
    def live():
        return {"status": "ok"}

    @app.get("/health/ready", tags=["health"], response_model=HealthOut)
    def ready():
        data = container.system.health()
        status_code = 200 if data["ready"] else 503
        return JSONResponse(status_code=status_code, content=data)

    @app.get("/metrics", tags=["health"])
    def prometheus_metrics():
        return PlainTextResponse(metrics.prometheus(), media_type="text/plain; version=0.0.4")

    if settings.serve_ui and settings.static_dir.exists():
        app.mount("/static", StaticFiles(directory=str(settings.static_dir)), name="static")
    if settings.serve_ui and settings.frontend_dist.exists():
        app.mount("/ui", StaticFiles(directory=str(settings.frontend_dist)), name="vue-assets")

    return app


app = create_app()


def run() -> None:
    import uvicorn

    settings = Settings.from_env()
    uvicorn.run(
        "backend.main:app",
        host="127.0.0.1",
        port=8000,
        reload=False,
        log_level=settings.log_level.lower(),
    )


if __name__ == "__main__":
    run()
