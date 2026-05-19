"""FastAPI 应用入口，负责初始化应用与注册全局异常处理。"""

import asyncio
from contextlib import asynccontextmanager, suppress
import logging

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from api.v1.endpoints import files_router, multipart_router, trash_router
from api.v1.router import api_v1_router
from core.config import get_settings
from core.database import AsyncSessionLocal, engine, init_models
from core.redis import close_redis
from services.file_service import file_service

settings = get_settings()
logger = logging.getLogger(__name__)


async def trash_cleanup_worker() -> None:
    """后台定时清理超过保留期的回收站节点。"""
    interval_seconds = max(settings.TRASH_CLEANUP_INTERVAL_MINUTES, 1) * 60

    while True:
        try:
            async with AsyncSessionLocal() as session:
                stats = await file_service.trash.cleanup_expired_trash(
                    db=session,
                    retention_days=settings.TRASH_RETENTION_DAYS,
                )
            if stats.cleaned_top_level_count > 0:
                logger.info(
                    "Auto trash cleanup completed: top_level=%s, nodes=%s, bytes=%s, minio_keys=%s",
                    stats.cleaned_top_level_count,
                    stats.deleted_node_count,
                    stats.deleted_file_bytes,
                    stats.minio_deleted_key_count,
                )
        except Exception as exc:
            logger.error("Auto trash cleanup worker failed: %s", exc, exc_info=True)

        await asyncio.sleep(interval_seconds)


@asynccontextmanager
async def lifespan(_: FastAPI):
    """应用生命周期：启动时建表，关闭时释放 Redis 与数据库连接。"""
    await init_models()
    cleanup_task: asyncio.Task[None] | None = None
    if settings.TRASH_AUTO_PURGE_ENABLED:
        cleanup_task = asyncio.create_task(trash_cleanup_worker())
    try:
        yield
    finally:
        if cleanup_task is not None:
            cleanup_task.cancel()
            with suppress(asyncio.CancelledError):
                await cleanup_task
        await close_redis()
        await engine.dispose()


app = FastAPI(
    title="NetDisk Backend API",
    version="1.0.0",
    lifespan=lifespan,
)


@app.exception_handler(RequestValidationError)
async def request_validation_exception_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
    """统一处理请求参数校验异常。"""
    return JSONResponse(
        status_code=422,
        content={"detail": "Request validation failed", "errors": exc.errors()},
    )


@app.exception_handler(HTTPException)
async def http_exception_handler(_: Request, exc: HTTPException) -> JSONResponse:
    """统一处理框架内抛出的 HTTP 异常。"""
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": exc.detail},
        headers=exc.headers,
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(_: Request, exc: Exception) -> JSONResponse:
    """兜底处理未捕获异常，避免泄露内部实现。"""
    logger.exception("Unhandled exception")
    return JSONResponse(status_code=500, content={"detail": "Internal server error"})


# 挂载 v1 版本路由，最终路径前缀为 /api/v1。
app.include_router(api_v1_router, prefix=settings.API_V1_STR)
app.include_router(files_router)
app.include_router(trash_router)
app.include_router(multipart_router)


@app.get("/")
async def root() -> dict[str, str]:
    """基础健康检查接口。"""
    return {"message": "NetDisk backend is running"}
