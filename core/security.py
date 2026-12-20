"""安全相关工具：密码哈希与 JWT 生成。"""

from datetime import datetime, timedelta, timezone
from typing import Optional

from jose import jwt
from passlib.context import CryptContext

from core.config import get_settings

settings = get_settings()

# JWT 算法配置
ALGORITHM = "HS256"
# 新密码使用 Argon2id。既有 bcrypt 用户下次成功登录时逐个升级。
pwd_context = CryptContext(schemes=["argon2", "bcrypt"], deprecated="auto", argon2__type="ID")


def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    """生成 JWT 访问令牌。"""
    to_encode = data.copy()
    expire = datetime.now(timezone.utc) + (
        expires_delta or timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    )
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, settings.SECRET_KEY, algorithm=ALGORITHM)


def verify_and_upgrade_password(plain_password: str, hashed_password: str) -> tuple[bool, str | None]:
    """只在校验成功且哈希方案过时时返回新哈希。"""
    return pwd_context.verify_and_update(plain_password, hashed_password)


def get_password_hash(password: str) -> str:
    """生成密码哈希值。"""
    return pwd_context.hash(password)
