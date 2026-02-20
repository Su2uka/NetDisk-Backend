from contextlib import asynccontextmanager
import logging

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from api.v1.router import api_v1_router
from core.config import get_settings
from core.database import engine, init_models

settings = get_settings()
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI):
    # 启动时自动建表（已存在则跳过）
    await init_models()
    yield
    # 关闭连接池，避免退出时连接析构警告
    await engine.dispose()


app = FastAPI(lifespan=lifespan)


@app.exception_handler(RequestValidationError)
async def request_validation_exception_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
    """统一处理请求参数校验错误。"""
    return JSONResponse(
        status_code=422,
        content={"detail": "Request validation failed", "errors": exc.errors()},
    )


@app.exception_handler(HTTPException)
async def http_exception_handler(_: Request, exc: HTTPException) -> JSONResponse:
    """统一处理框架 HTTP 异常。"""
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": exc.detail},
        headers=exc.headers,
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(_: Request, exc: Exception) -> JSONResponse:
    """兜底处理未捕获异常，避免泄露内部实现细节。"""
    logger.exception("Unhandled exception", exc_info=exc)
    return JSONResponse(status_code=500, content={"detail": "Internal server error"})


# 挂载 v1 版本 API，最终路径形如 /api/v1/...
app.include_router(api_v1_router, prefix=settings.API_V1_STR)


@app.get("/")
async def root():
    # 健康检查/默认欢迎接口
    return {"message": "Hello World"}
