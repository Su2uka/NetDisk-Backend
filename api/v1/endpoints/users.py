"""用户相关接口。"""

from fastapi import APIRouter, Depends

from api.v1.dependencies import get_current_user
from models.user import User
from schemas import ResponseSchema
from schemas.user import UserMeData
from services.user_service import user_service

router = APIRouter(prefix="/users", tags=["用户"])


@router.get("/me", response_model=ResponseSchema[UserMeData])
async def get_current_user_info(
    current_user: User = Depends(get_current_user),
) -> ResponseSchema[UserMeData]:
    """获取当前登录用户信息。"""
    data = user_service.build_me_data(current_user)
    return ResponseSchema[UserMeData](code=200, message="获取成功", data=data)
