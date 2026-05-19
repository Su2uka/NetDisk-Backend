"""回收站与生命周期管理接口。"""

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from api.v1.dependencies import get_current_user
from core.database import get_db
from models.user import User
from schemas import ResponseSchema
from schemas.file import (
    PermanentDeleteData,
    RestoreData,
    TrashClearData,
    TrashListData,
    TrashRestoreAllData,
)
from services.file_service import FileServiceError, file_service

router = APIRouter(prefix="/api/v1/files", tags=["回收站管理"])


@router.get("/trash", response_model=ResponseSchema[TrashListData])
async def list_trash_files(
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ResponseSchema[TrashListData]:
    """获取回收站列表（仅展示显式删除的顶层节点）。"""
    try:
        result = await file_service.list_trash_files(
            db=db,
            current_user=current_user,
            skip=skip,
            limit=limit,
        )
    except FileServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

    return ResponseSchema[TrashListData](
        code=200,
        message="获取回收站列表成功",
        data=result,
    )


@router.delete("/trash", response_model=ResponseSchema[TrashClearData])
async def clear_trash(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ResponseSchema[TrashClearData]:
    """一键清空当前用户回收站。"""
    try:
        result = await file_service.clear_trash(
            db=db,
            current_user=current_user,
        )
    except FileServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

    return ResponseSchema[TrashClearData](
        code=200,
        message=f"清空回收站成功，共清理{result.deleted_file_count}个文件，释放{result.freed_size}字节",
        data=result,
    )


@router.post("/trash/restore", response_model=ResponseSchema[TrashRestoreAllData])
async def restore_all_from_trash(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ResponseSchema[TrashRestoreAllData]:
    """恢复当前用户回收站中的全部顶层节点。"""
    try:
        result = await file_service.restore_all_from_trash(
            db=db,
            current_user=current_user,
        )
    except FileServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

    return ResponseSchema[TrashRestoreAllData](
        code=200,
        message="全部恢复成功",
        data=result,
    )


@router.post("/{file_id}/restore", response_model=ResponseSchema[RestoreData])
async def restore_from_trash(
    file_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ResponseSchema[RestoreData]:
    """从回收站恢复文件/文件夹。"""
    try:
        result = await file_service.restore_from_trash(
            db=db,
            current_user=current_user,
            file_id=file_id,
        )
    except FileServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

    return ResponseSchema[RestoreData](
        code=200,
        message="恢复成功",
        data=result,
    )


@router.delete("/{file_id}/permanent", response_model=ResponseSchema[PermanentDeleteData])
async def permanent_delete(
    file_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ResponseSchema[PermanentDeleteData]:
    """彻底删除回收站节点并返还容量。"""
    try:
        result = await file_service.permanent_delete(
            db=db,
            current_user=current_user,
            file_id=file_id,
        )
    except FileServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

    return ResponseSchema[PermanentDeleteData](
        code=200,
        message="彻底删除成功",
        data=result,
    )
