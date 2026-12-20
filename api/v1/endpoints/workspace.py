"""当前用户的云盘概览。"""

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from api.v1.dependencies import get_current_user
from core.database import get_db
from models.user import User
from schemas.response import ResponseSchema
from schemas.workspace import WorkspaceOverview
from services.workspace_service import get_workspace_overview

router = APIRouter(prefix="/workspace", tags=["空间概览"])


@router.get("/overview", response_model=ResponseSchema[WorkspaceOverview])
async def overview(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ResponseSchema[WorkspaceOverview]:
    """按类型汇总可用文件和容量，另列回收站占用、最近更新和最大的 10 个文件。"""
    data = await get_workspace_overview(db, user_id=current_user.id)
    return ResponseSchema[WorkspaceOverview](data=data)
