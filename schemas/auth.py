"""鉴权相关请求/响应模型。"""

from typing import Literal

from pydantic import BaseModel


class Token(BaseModel):
    """登录成功后的令牌结构。"""

    # 访问令牌字符串
    access_token: str
    # 鉴权协议要求该字段固定为 bearer
    access_token: str
    token_type: Literal["bearer"]
    refresh_token: str | None = None
    expires_in: int | None = None


class RefreshTokenRequest(BaseModel):
    """刷新访问令牌请求体。"""

    refresh_token: str


class LogoutRequest(BaseModel):
    """退出登录请求体。"""

    refresh_token: str


class LogoutData(BaseModel):
    """退出登录响应数据。"""

    success: bool
