"""数据库连接与会话管理模块。"""

from collections.abc import AsyncGenerator

from sqlalchemy import Column, DateTime
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import declarative_base
from sqlalchemy.sql import func

from core.config import get_settings

settings = get_settings()

# 异步数据库引擎
engine = create_async_engine(
    settings.database_url,
    echo=settings.DB_ECHO,
    pool_pre_ping=True,
    hide_parameters=True,
)

# 异步会话工厂
AsyncSessionLocal = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


class TimestampBase:
    """为所有 ORM 模型提供创建时间与更新时间字段。"""

    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False, comment="Created at")
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
        comment="Updated at",
    )


# ORM 基类
Base = declarative_base(cls=TimestampBase)


async def init_models() -> None:
    """创建缺失表。既有表的字段变更需单独迁移。"""
    import models.file_nodes  # noqa: F401
    import models.share_links  # noqa: F401
    import models.upload_tasks  # noqa: F401
    import models.user  # noqa: F401

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """提供请求级事务会话，自动提交与回滚。"""
    async with AsyncSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
