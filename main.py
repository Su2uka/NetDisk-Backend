"""FastAPI 应用入口，负责初始化应用与注册全局异常处理。"""

import asyncio
from contextlib import AsyncExitStack, asynccontextmanager, suppress
import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from api.health import router as health_router
from api.v1.router import api_v1_router
from core.config import get_settings
from core.database import AsyncSessionLocal, engine, init_models
from core.redis import close_redis
from core.s3_client import bucket_client, ensure_bucket, s3_client
from services.file_service import file_service

settings = get_settings()
logger = logging.getLogger(__name__)


async def trash_cleanup_worker() -> None:
    """后台定时清理超过保留期的回收站节点。"""
    interval_seconds = settings.TRASH_CLEANUP_INTERVAL_MINUTES * 60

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
    """启动失败和正常退出都释放资源，先停后台任务再关闭连接。"""
    async with AsyncExitStack() as stack:
        stack.push_async_callback(engine.dispose)
        stack.push_async_callback(close_redis)
        stack.callback(s3_client.close)
        stack.callback(bucket_client.close)

        await init_models()
        if settings.MINIO_AUTO_CREATE_BUCKET:
            await asyncio.to_thread(ensure_bucket)
        if settings.TRASH_AUTO_PURGE_ENABLED:
            task = asyncio.create_task(trash_cleanup_worker(), name="trash-cleanup")
            stack.push_async_callback(cancel_worker, task)
        yield


async def cancel_worker(task: asyncio.Task[None]) -> None:
    task.cancel()
    with suppress(asyncio.CancelledError):
        await task


async def request_validation_exception_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
    """剔除原始输入和异常对象，避免回显密码、上传内容或触发 JSON 序列化错误。"""
    errors = [
        {key: error[key] for key in ("loc", "type", "msg")}
        for error in exc.errors()
    ]
    return JSONResponse(
        status_code=422,
        content={"detail": "Request validation failed", "errors": errors},
    )


async def unhandled_exception_handler(_: Request, exc: Exception) -> JSONResponse:
    """兜底处理未捕获异常，避免泄露内部实现。"""
    logger.exception("Unhandled exception")
    return JSONResponse(status_code=500, content={"detail": "Internal server error"})


async def root() -> dict[str, str]:
    """兼容旧版健康检查。"""
    return {"message": "NetDisk backend is running"}


def create_app() -> FastAPI:
    app = FastAPI(
        title="AeroDrive API",
        version="2.0.0",
        lifespan=lifespan,
        exception_handlers={
            RequestValidationError: request_validation_exception_handler,
            Exception: unhandled_exception_handler,
        },
    )
    app.add_api_route("/", root, include_in_schema=False)
    app.include_router(health_router)
    app.include_router(api_v1_router, prefix=settings.API_V1_STR)
    return app


app = create_app()
