"""应用配置模块，集中管理环境变量读取。"""

from functools import lru_cache

from pydantic import Field, PositiveInt, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL


class Settings(BaseSettings):
    """应用配置项定义。"""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",  # .env 也供 Compose 读取 MYSQL_ROOT_PASSWORD 等变量
        hide_input_in_errors=True,
    )

    # 兼容既有部署的完整连接串。开发环境直接复用 Compose 的数据库配置。
    DATABASE_URL: str | None = Field(default=None, repr=False)
    MYSQL_DATABASE: str = "netdisk_db"
    MYSQL_USER: str = "netdisk_user"
    MYSQL_PASSWORD: str | None = Field(default=None, repr=False)
    DB_ECHO: bool = False

    # 鉴权配置
    SECRET_KEY: str = Field(min_length=32, repr=False)
    ACCESS_TOKEN_EXPIRE_MINUTES: PositiveInt = 120
    REFRESH_TOKEN_EXPIRE_DAYS: PositiveInt = 7

    # 邮件配置
    RESEND_API_KEY: str = Field(default="", repr=False)
    EMAIL_FROM: str = "no-reply <no-reply@aerodrive.cloud>"

    # API 路由配置
    API_V1_STR: str = "/api/v1"

    # 缓存配置
    REDIS_URL: str = Field(default="redis://127.0.0.1:6379/0", repr=False)

    # 对象存储配置
    MINIO_ACCESS_KEY: str = Field(min_length=1, repr=False)
    MINIO_SECRET_KEY: str = Field(min_length=1, repr=False)
    MINIO_ENDPOINT: str = "127.0.0.1:9000"
    MINIO_BUCKET: str = "aerodrive-bucket"
    MINIO_SECURE: bool = False
    MINIO_AUTO_CREATE_BUCKET: bool = False

    # 缩略图配置
    THUMBNAIL_MAX_ORIGINAL_BYTES: PositiveInt = 100 * 1024 * 1024

    # 回收站自动清理配置
    TRASH_AUTO_PURGE_ENABLED: bool = True
    TRASH_RETENTION_DAYS: PositiveInt = 30
    TRASH_CLEANUP_INTERVAL_MINUTES: PositiveInt = 60

    @field_validator("SECRET_KEY")
    @classmethod
    def validate_secret(cls, value: str) -> str:
        if len(value.strip()) < 32 or value == "replace-with-a-long-random-secret":
            raise ValueError("SECRET_KEY 需要至少 32 个字符，请使用独立随机值")
        return value

    @model_validator(mode="after")
    def require_database(self) -> "Settings":
        if not self.DATABASE_URL and not self.MYSQL_PASSWORD:
            raise ValueError("请配置 DATABASE_URL 或 MYSQL_PASSWORD")
        return self

    @property
    def database_url(self) -> str | URL:
        return self.DATABASE_URL or URL.create(
            "mysql+aiomysql",
            username=self.MYSQL_USER,
            password=self.MYSQL_PASSWORD,
            host="127.0.0.1",
            port=3306,
            database=self.MYSQL_DATABASE,
            query={"charset": "utf8mb4"},
        )


@lru_cache()
def get_settings() -> Settings:
    """获取全局缓存的配置实例。"""
    return Settings()
