"""应用配置模块，集中管理环境变量读取。"""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """应用配置项定义。"""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
    )

    # 数据库配置
    DATABASE_URL: str
    DB_ECHO: bool = True

    # 鉴权配置
    SECRET_KEY: str
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 120
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7

    # 邮件配置
    RESEND_API_KEY: str
    EMAIL_FROM: str = "no-reply <no-reply@aerodrive.cloud>"

    # API 路由配置
    API_V1_STR: str = "/api/v1"

    # 缓存配置
    REDIS_URL: str = "redis://127.0.0.1:6379/0"

    # 对象存储配置
    MINIO_ACCESS_KEY: str
    MINIO_SECRET_KEY: str
    MINIO_ENDPOINT: str = "127.0.0.1:9000"
    MINIO_BUCKET: str = "aerodrive-bucket"
    MINIO_SECURE: bool = False

    # 缩略图配置
    THUMBNAIL_MAX_ORIGINAL_BYTES: int = 100 * 1024 * 1024

    # 回收站自动清理配置
    TRASH_AUTO_PURGE_ENABLED: bool = True
    TRASH_RETENTION_DAYS: int = 30
    TRASH_CLEANUP_INTERVAL_MINUTES: int = 60


@lru_cache()
def get_settings() -> Settings:
    """获取全局缓存的配置实例。"""
    return Settings()
