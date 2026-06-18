"""认证相关接口。"""

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_db
from schemas.auth import LogoutData, LogoutRequest, RefreshTokenRequest, Token
from schemas.response import ResponseSchema
from schemas.user import SendCodeData, SendCodeRequest, UserRegisterRequest, UserResponse
from services.auth_service import auth_service

router = APIRouter(prefix="/auth", tags=["鉴权"])


@router.post("/login", response_model=Token)
async def login_for_token(
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: AsyncSession = Depends(get_db),
) -> Token:
    """登录接口（username 字段承载邮箱）。"""
    token = await auth_service.login(
        db=db,
        email=form_data.username,
        password=form_data.password,
    )

    if token is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="邮箱或密码错误",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return token


@router.post("/refresh", response_model=Token)
async def refresh_access_token(
    request_data: RefreshTokenRequest,
    db: AsyncSession = Depends(get_db),
) -> Token:
    """使用刷新令牌轮换并签发新的访问令牌。"""
    return await auth_service.refresh_access_token(
        db=db,
        refresh_token=request_data.refresh_token,
    )


@router.post("/logout", response_model=ResponseSchema[LogoutData])
async def logout(
    request_data: LogoutRequest,
) -> ResponseSchema[LogoutData]:
    """退出登录，使当前刷新令牌失效。"""
    await auth_service.logout(refresh_token=request_data.refresh_token)
    return ResponseSchema[LogoutData](
        code=200,
        message="退出登录成功",
        data=LogoutData(success=True),
    )


@router.post("/send-code", response_model=ResponseSchema[SendCodeData])
async def send_registration_code(
    request_data: SendCodeRequest,
    db: AsyncSession = Depends(get_db),
) -> ResponseSchema[SendCodeData]:
    """发送注册邮箱验证码。"""
    await auth_service.request_registration_code(db=db, email=request_data.email)
    return ResponseSchema[SendCodeData](
        code=200,
        message="验证码发送成功",
        data=SendCodeData(email=request_data.email, expires_in=300),
    )


@router.post("/register", status_code=status.HTTP_201_CREATED, response_model=ResponseSchema[UserResponse])
async def register_user(
    request_data: UserRegisterRequest,
    db: AsyncSession = Depends(get_db),
) -> ResponseSchema[UserResponse]:
    """用户提交注册（含邮箱验证码校验）。"""
    user = await auth_service.register_user(db=db, register_data=request_data)

    return ResponseSchema[UserResponse](
        code=200,
        message="注册成功",
        data=user,
    )
