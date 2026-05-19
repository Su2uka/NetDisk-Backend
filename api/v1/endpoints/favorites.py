"""收藏相关接口。"""

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from api.v1.dependencies import get_current_user
from core.database import get_db
from exceptions import FileServiceError
from models.user import User
from schemas import ResponseSchema
from schemas.favorite import (
    FavoriteAddRequest,
    FavoriteBatchRemoveData,
    FavoriteBatchRemoveRequest,
    FavoriteFileData,
    FavoriteListData,
)
from services.favorite_service import favorite_service

router = APIRouter(prefix="/favorites", tags=["收藏管理"])


@router.get("/list", response_model=ResponseSchema[FavoriteListData])
async def list_favorites(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1),
    sort_by: Literal["name", "created_at", "updated_at", "size"] = Query(default="created_at"),
    order: Literal["asc", "desc"] = Query(default="desc"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ResponseSchema[FavoriteListData]:
    """分页获取当前用户收藏的文件/文件夹列表。"""
    data = await favorite_service.list_favorites(
        db=db,
        current_user=current_user,
        page=page,
        page_size=page_size,
        sort_by=sort_by,
        order=order,
    )
    return ResponseSchema[FavoriteListData](code=200, message="获取收藏列表成功", data=data)


@router.post("/add", response_model=ResponseSchema[FavoriteFileData])
async def add_favorite(
    request: FavoriteAddRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ResponseSchema[FavoriteFileData]:
    """将指定文件或文件夹加入收藏。"""
    try:
        data, already_starred = await favorite_service.add_favorite(
            db=db,
            current_user=current_user,
            file_id=request.file_id,
        )
    except FileServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

    message = "已在收藏中" if already_starred else "收藏成功"
    return ResponseSchema[FavoriteFileData](code=200, message=message, data=data)


@router.delete("/{file_id}", response_model=ResponseSchema[FavoriteFileData])
async def remove_favorite(
    file_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ResponseSchema[FavoriteFileData]:
    """将指定文件或文件夹从收藏中移除。"""
    try:
        data = await favorite_service.remove_favorite(
            db=db,
            current_user=current_user,
            file_id=file_id,
        )
    except FileServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

    return ResponseSchema[FavoriteFileData](code=200, message="已取消收藏", data=data)


@router.post(
    "/batch-remove",
    response_model=ResponseSchema[FavoriteBatchRemoveData],
    response_model_exclude_none=True,
)
async def batch_remove_favorites(
    request: FavoriteBatchRemoveRequest,
    response: Response,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ResponseSchema[FavoriteBatchRemoveData]:
    """批量取消当前用户的文件/文件夹收藏。"""
    data = await favorite_service.batch_remove_favorites(
        db=db,
        current_user=current_user,
        file_ids=request.file_ids,
    )
    if data.failed:
        response.status_code = status.HTTP_207_MULTI_STATUS
        return ResponseSchema[FavoriteBatchRemoveData](code=207, message="部分取消成功", data=data)

    return ResponseSchema[FavoriteBatchRemoveData](
        code=200,
        message=f"已取消 {data.removed_count} 个收藏",
        data=data,
    )
