"""MinIO 客户端初始化模块。"""

from minio import Minio

from core.config import get_settings

settings = get_settings()

# 全局 MinIO 客户端
minio_client = Minio(
    endpoint=settings.MINIO_ENDPOINT,
    access_key=settings.MINIO_ACCESS_KEY,
    secret_key=settings.MINIO_SECRET_KEY,
    secure=settings.MINIO_SECURE,
)
