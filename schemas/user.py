"""用户相关请求/响应模型。"""

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class SendCodeRequest(BaseModel):
    """发送注册验证码请求。"""

    email: EmailStr


class SendCodeData(BaseModel):
    """发送注册验证码响应数据。"""

    email: EmailStr
    expires_in: int


class UserRegisterRequest(BaseModel):
    """用户注册请求。"""

    email: EmailStr
    code: str = Field(min_length=6, max_length=6)
    password: str = Field(min_length=6, max_length=50)


class UserCreate(BaseModel):
    """用户创建数据。"""

    email: EmailStr
    password_hash: str
    username: str
    avatar: str | None = None


class UserResponse(BaseModel):
    """返回前端的脱敏用户信息。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    email: EmailStr
    username: str
    avatar: str | None


class UserMeData(BaseModel):
    """当前登录用户信息。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str
    username: str | None
    avatar: str | None
    total_capacity: int
    used_capacity: int
    is_admin: int
    status: int
