"""Redis 客户端模块。"""

import redis.asyncio as redis

from core.config import get_settings

settings = get_settings()

# 全局 Redis 异步客户端
redis_client = redis.from_url(settings.REDIS_URL, decode_responses=True)


async def close_redis() -> None:
    """在应用退出时关闭 Redis 连接池。"""
    await redis_client.aclose()
