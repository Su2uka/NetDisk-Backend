import redis.asyncio as redis
from core.config import get_settings

settings = get_settings()

# 创建全局的异步 Redis 客户端实例
# decode_responses=True 会自动把存入的 bytes 转换成 string 返回，省去手动 decode 的麻烦
redis_client = redis.from_url(settings.REDIS_URL, decode_responses=True)

async def close_redis():
    """关闭 Redis 连接池（供主程序 lifespan 退出时调用）"""
    await redis_client.aclose()