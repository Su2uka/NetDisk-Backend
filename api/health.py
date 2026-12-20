"""Read-only health endpoints. Keep credentials and upstream errors out of responses."""

import asyncio
from collections.abc import Awaitable
from typing import Literal

from fastapi import APIRouter, Response
from pydantic import BaseModel
from sqlalchemy import text

from core.database import engine
from core.redis import redis_client
from core.s3_client import check_bucket

router = APIRouter(prefix="/health", tags=["服务状态"])


class Readiness(BaseModel):
    status: Literal["ok", "unavailable"]
    checks: dict[str, bool]


async def _check_database() -> bool:
    async with engine.connect() as connection:
        return await connection.scalar(text("SELECT 1")) == 1


async def _probe(operation: Awaitable[bool]) -> bool:
    try:
        async with asyncio.timeout(3):
            return bool(await operation)
    except Exception:
        return False


@router.get("/live")
async def live() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/ready", responses={503: {"model": Readiness}})
async def ready(response: Response) -> Readiness:
    checks = {
        "database": _check_database(),
        "redis": redis_client.ping(),
        "storage": asyncio.to_thread(check_bucket),
    }
    results = await asyncio.gather(*(_probe(check) for check in checks.values()))
    healthy = all(results)
    if not healthy:
        response.status_code = 503
    return Readiness(status="ok" if healthy else "unavailable", checks=dict(zip(checks, results)))
