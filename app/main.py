"""FastAPI 应用入口：模板 + 静态资源 + API 全部由同一个进程提供。"""

from __future__ import annotations

import logging
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from . import deps
from .config import Settings, settings as default_settings
from .routers import api, pages

BASE_DIR = Path(__file__).resolve().parent
log = logging.getLogger("app")


def configure_logging(level: str) -> None:
    if logging.getLogger().handlers:
        logging.getLogger().setLevel(level.upper())
        return
    logging.basicConfig(
        level=level.upper(),
        format="%(asctime)s %(levelname)-7s [%(name)s] %(threadName)s: %(message)s",
    )


def create_app(settings: Settings | None = None) -> FastAPI:
    cfg = settings or default_settings
    configure_logging(cfg.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        client, service = deps.build(cfg)
        app.state.client = client
        app.state.data_service = service
        client.start()
        log.info("服务启动：baostock 工作线程就绪")
        if cfg.warmup:
            service.warmup()
        try:
            yield
        finally:
            client.stop()
            log.info("服务关闭：已断开 baostock 连接")

    app = FastAPI(title="分红回本年限计算器", version="2.0.0", lifespan=lifespan, docs_url="/api/docs", openapi_url="/api/openapi.json")
    app.state.settings = cfg
    app.state.asset_version = str(int(time.time()))

    @app.exception_handler(RequestValidationError)
    async def validation_handler(request: Request, exc: RequestValidationError):
        first = exc.errors()[0] if exc.errors() else {}
        field = ".".join(str(p) for p in first.get("loc", [])[1:]) or "参数"
        return JSONResponse({"success": False, "error": f"参数格式有误：{field}"}, status_code=422)

    app.include_router(api.router, prefix="/api")
    app.include_router(pages.router)
    app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")
    return app


app = create_app()
