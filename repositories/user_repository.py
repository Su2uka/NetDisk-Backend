"""用户仓储。"""

from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from models.user import User
from repositories.base_repository import BaseRepository


class UserRepository(BaseRepository[User]):
    """用户数据访问层。"""

    def __init__(self):
        super().__init__(User)

    async def get_by_email(self, db: AsyncSession, email: str) -> Optional[User]:
        """按邮箱查询用户。"""
        result = await db.execute(select(User).where(User.email == email))
        return result.scalars().first()


user_repository = UserRepository()
