"""API v1 共享依赖：解析令牌并获取当前用户。"""

from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from jose import JWTError, jwt
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import get_settings
from core.database import get_db
from core.security import ALGORITHM
from models.user import User
from repositories.user_repository import user_repository

settings = get_settings()
# OAuth2 Bearer 令牌提取器
oauth2_scheme = OAuth2PasswordBearer(tokenUrl=f"{settings.API_V1_STR}/auth/login")


async def get_current_user(
    db: AsyncSession = Depends(get_db),
    token: str = Depends(oauth2_scheme),
) -> User:
    """解析 Bearer Token 并返回当前登录用户。"""
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="登录状态无效或已过期",
        headers={"WWW-Authenticate": "Bearer"},
    )

    try:
        payload = jwt.decode(
            token,
            settings.SECRET_KEY,
            algorithms=[ALGORITHM],
            options={"require_exp": True},
        )
        subject = payload.get("sub")
        if subject is None or payload.get("token_type") != "access":
            raise credentials_exception
        user_id = int(subject)
    except (JWTError, ValueError, TypeError) as exc:
        raise credentials_exception from exc

    user = await user_repository.get(db, user_id)
    if user is None or user.status != 1:
        raise credentials_exception

    return user
