"""认证业务服务。"""

from datetime import datetime, timedelta, timezone
from secrets import randbelow, token_urlsafe
from urllib.parse import urlencode
from uuid import uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from core.config import get_settings
from core.redis import redis_client
from core.security import create_access_token, get_password_hash, verify_password
from exceptions import (
    EmailAlreadyRegisteredError,
    RefreshTokenInvalidOrExpiredError,
    VerificationCodeInvalidOrExpiredError,
    VerificationCodeSendFailedError,
)
from models.user import User
from repositories.user_repository import user_repository
from schemas.auth import Token
from schemas.user import UserCreate, UserRegisterRequest
from services.email_service import email_service

settings = get_settings()

DICEBEAR_AVATAR_URL = "https://api.dicebear.com/9.x/thumbs/svg"


def build_default_avatar_url() -> str:
    query = urlencode(
        {
            "seed": f"user-{uuid4().hex}",
        }
    )
    return f"{DICEBEAR_AVATAR_URL}?{query}"


class AuthService:
    """处理登录、验证码与注册流程。"""

    def __init__(self):
        self.user_repository = user_repository

    @staticmethod
    def _refresh_token_key(refresh_token: str) -> str:
        return f"refresh_token:{refresh_token}"

    @staticmethod
    def _refresh_token_ttl_seconds() -> int:
        return settings.REFRESH_TOKEN_EXPIRE_DAYS * 24 * 60 * 60

    async def _create_refresh_token(self, user_id: int) -> str:
        refresh_token = token_urlsafe(32)
        await redis_client.setex(
            self._refresh_token_key(refresh_token),
            self._refresh_token_ttl_seconds(),
            str(user_id),
        )
        return refresh_token

    async def _issue_token_pair(self, user_id: int) -> Token:
        access_token_expires = timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
        access_token = create_access_token(
            data={
                "sub": str(user_id),
                "token_type": "access",
            },
            expires_delta=access_token_expires,
        )
        refresh_token = await self._create_refresh_token(user_id)
        return Token(
            access_token=access_token,
            refresh_token=refresh_token,
            token_type="bearer",
            expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        )

    async def authenticate_user(self, db: AsyncSession, email: str, password: str) -> User | None:
        """校验邮箱与密码，匹配时返回用户对象。"""
        user = await self.user_repository.get_by_email(db, email)
        if user is None:
            return None
        if not verify_password(password, user.password_hash):
            return None
        return user

    async def login(self, db: AsyncSession, email: str, password: str) -> Token | None:
        """登录并签发访问令牌。"""
        user = await self.authenticate_user(db, email, password)
        if user is None:
            return None

        user.last_login_at = datetime.now(timezone.utc)

        return await self._issue_token_pair(int(user.id))

    async def refresh_access_token(self, db: AsyncSession, refresh_token: str) -> Token:
        """使用刷新令牌轮换并签发新的访问令牌。"""
        redis_key = self._refresh_token_key(refresh_token)
        user_id_raw = await redis_client.get(redis_key)
        if user_id_raw is None:
            raise RefreshTokenInvalidOrExpiredError()

        try:
            user_id = int(user_id_raw)
        except (TypeError, ValueError) as exc:
            await redis_client.delete(redis_key)
            raise RefreshTokenInvalidOrExpiredError() from exc

        user = await self.user_repository.get(db, user_id)
        if user is None:
            await redis_client.delete(redis_key)
            raise RefreshTokenInvalidOrExpiredError()

        await redis_client.delete(redis_key)
        return await self._issue_token_pair(user_id)

    async def logout(self, refresh_token: str) -> None:
        """删除刷新令牌，使当前登录会话失效。"""
        await redis_client.delete(self._refresh_token_key(refresh_token))

    async def request_registration_code(self, db: AsyncSession, email: str) -> bool:
        """发送并缓存注册验证码。"""
        existing_user = await self.user_repository.get_by_email(db, email)
        if existing_user is not None:
            raise EmailAlreadyRegisteredError()

        code = f"{randbelow(1_000_000):06d}"
        redis_key = f"register_code:{email}"

        await redis_client.setex(redis_key, 300, code)

        sent = await email_service.send_verification_code(to_email=email, code=code)
        if not sent:
            raise VerificationCodeSendFailedError()

        return True

    async def register_user(self, db: AsyncSession, register_data: UserRegisterRequest) -> User:
        """提交注册并校验验证码。"""
        redis_key = f"register_code:{register_data.email}"
        cached_code = await redis_client.get(redis_key)
        if cached_code is None or cached_code != register_data.code:
            raise VerificationCodeInvalidOrExpiredError()

        existing_user = await self.user_repository.get_by_email(db, register_data.email)
        if existing_user is not None:
            raise EmailAlreadyRegisteredError()

        password_hash = get_password_hash(register_data.password)
        username = register_data.email.split("@", maxsplit=1)[0]
        user_create = UserCreate(
            email=register_data.email,
            password_hash=password_hash,
            username=username,
            avatar=build_default_avatar_url(),
        )

        user = await self.user_repository.create(db, user_create)
        await redis_client.delete(redis_key)
        return user


auth_service = AuthService()
