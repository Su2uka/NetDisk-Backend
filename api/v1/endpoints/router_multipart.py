"""高并发分片上传接口。"""

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from api.v1.dependencies import get_current_user
from core.database import get_db
from models.user import User
from schemas import ResponseSchema
from schemas.file import (
    MultipartAbortData,
    MultipartCompleteData,
    MultipartCompleteRequest,
    MultipartInitData,
    MultipartInitRequest,
)
from services.file_service import FileServiceError, file_service

router = APIRouter(prefix="/api/v1/files/multipart", tags=["分片上传引擎"])


@router.post("/init", response_model=ResponseSchema[MultipartInitData])
async def init_multipart_upload(
    request: MultipartInitRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ResponseSchema[MultipartInitData]:
    """初始化分片上传，返回未完成分片预签名 URL 与已完成分片列表。"""
    try:
        result = await file_service.init_multipart_upload(
            db=db,
            current_user=current_user,
            file_name=request.file_name,
            file_size=request.file_size,
            total_parts=request.total_parts,
            file_hash=request.file_hash,
            parent_id=request.parent_id,
            upload_id=request.upload_id,
        )
    except FileServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

    return ResponseSchema[MultipartInitData](
        code=200,
        message="初始化分片上传成功",
        data=result,
    )


@router.post("/complete", response_model=ResponseSchema[MultipartCompleteData])
async def complete_multipart_upload(
    request: MultipartCompleteRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ResponseSchema[MultipartCompleteData]:
    """完成分片上传并创建逻辑文件记录。"""
    try:
        result = await file_service.complete_multipart_upload(
            db=db,
            current_user=current_user,
            upload_id=request.upload_id,
            parts=request.parts,
        )
    except FileServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

    return ResponseSchema[MultipartCompleteData](
        code=200,
        message="分片上传合并成功",
        data=result,
    )


@router.delete("/abort", response_model=ResponseSchema[MultipartAbortData])
async def abort_multipart_upload(
    upload_id: str = Query(..., min_length=1),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ResponseSchema[MultipartAbortData]:
    """取消分片上传（幂等接口，不存在的 upload_id 也返回成功）。"""
    try:
        result = await file_service.abort_multipart_upload(
            db=db,
            current_user=current_user,
            upload_id=upload_id,
        )
    except FileServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

    return ResponseSchema[MultipartAbortData](
        code=200,
        message="取消分片上传成功",
        data=result,
    )
