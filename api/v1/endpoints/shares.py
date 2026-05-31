"""分享相关接口。"""

from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from api.v1.dependencies import get_current_user
from core.database import get_db
from exceptions import FileServiceError, ShareServiceError
from models.user import User
from schemas import ResponseSchema
from schemas.share import (
    ShareBatchCancelData,
    ShareBatchCancelRequest,
    ShareCancelData,
    ShareCredentialsData,
    ShareCreateData,
    ShareCreateRequest,
    ShareListData,
    ShareSaveData,
    SharedFileListItem,
    ShareSaveRequest,
    ShareVerifyData,
    ShareVerifyRequest,
)
from services.share_service import share_service

router = APIRouter(prefix="/shares", tags=["分享管理"])


@router.post("", response_model=ResponseSchema[ShareCreateData])
async def create_share(
    request: ShareCreateRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ResponseSchema[ShareCreateData]:
    """创建分享口令。"""
    try:
        data = await share_service.create_share(
            db=db,
            current_user=current_user,
            file_id=request.file_id,
            expire_days=request.expire_days,
            need_extract_code=request.need_extract_code,
        )
    except (ShareServiceError, FileServiceError) as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

    return ResponseSchema[ShareCreateData](code=200, message="分享创建成功", data=data)


@router.get("/list", response_model=ResponseSchema[ShareListData])
async def list_my_shares(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1),
    sort_by: Literal["name", "view_count", "save_count", "created_at"] = Query(default="created_at"),
    order: Literal["asc", "desc"] = Query(default="desc"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ResponseSchema[ShareListData]:
    """获取当前用户创建的分享列表"""
    data = await share_service.list_my_shares(
        db=db,
        current_user=current_user,
        page=page,
        page_size=page_size,
        sort_by=sort_by,
        order=order,
    )
    return ResponseSchema[ShareListData](code=200, message="获取分享列表成功", data=data)


@router.post("/{share_id}/cancel", response_model=ResponseSchema[ShareCancelData])
async def cancel_share(
    share_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ResponseSchema[ShareCancelData]:
    """鍙栨秷褰撳墠鐢ㄦ埛鍒涘缓鐨勬寚瀹氬垎浜€?"""
    try:
        data = await share_service.cancel_share(
            db=db,
            current_user=current_user,
            share_id=share_id,
        )
    except (ShareServiceError, FileServiceError) as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

    return ResponseSchema[ShareCancelData](code=200, message="分享已取消", data=data)


@router.post(
    "/batch-cancel",
    response_model=ResponseSchema[ShareBatchCancelData],
    response_model_exclude_none=True,
)
async def batch_cancel_shares(
    request: ShareBatchCancelRequest,
    response: Response,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ResponseSchema[ShareBatchCancelData]:
    """鎵归噺鍙栨秷褰撳墠鐢ㄦ埛鍒涘缓鐨勫垎浜€?"""
    data = await share_service.batch_cancel_shares(
        db=db,
        current_user=current_user,
        share_ids=request.share_ids,
    )
    if data.failed:
        response.status_code = status.HTTP_207_MULTI_STATUS
        return ResponseSchema[ShareBatchCancelData](code=207, message="部分取消成功", data=data)

    return ResponseSchema[ShareBatchCancelData](
        code=200,
        message=f"已取消 {data.cancelled_count} 个分享",
        data=data,
    )


@router.get("/{share_id}/credentials", response_model=ResponseSchema[ShareCredentialsData])
async def get_my_share_credentials(
    share_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ResponseSchema[ShareCredentialsData]:
    """鍒嗕韩鑰呮煡鐪嬭嚜宸卞垎浜殑鍙ｄ护涓庢彁鍙栫爜銆?"""
    try:
        data = await share_service.get_my_share_credentials(
            db=db,
            current_user=current_user,
            share_id=share_id,
        )
    except (ShareServiceError, FileServiceError) as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

    return ResponseSchema[ShareCredentialsData](code=200, message="鑾峰彇鍒嗕韩鍙ｄ护鎴愬姛", data=data)


@router.post("/{share_key}/verify", response_model=ResponseSchema[ShareVerifyData])
async def verify_share_and_get_token(
    share_key: str,
    request: ShareVerifyRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ResponseSchema[ShareVerifyData]:
    """校验口令与提取码，并下发短效 Share Token。"""
    try:
        data = await share_service.verify_share_and_issue_token(
            db=db,
            current_user=current_user,
            share_key=share_key,
            extract_code=request.extract_code,
        )
    except (ShareServiceError, FileServiceError) as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

    return ResponseSchema[ShareVerifyData](code=200, message="验证成功", data=data)


@router.get("/files", response_model=ResponseSchema[list[SharedFileListItem]])
async def list_shared_files(
    parent_id: int | None = Query(default=None, ge=1),
    x_share_token: str = Header(..., alias="X-Share-Token"),
    db: AsyncSession = Depends(get_db),
) -> ResponseSchema[list[SharedFileListItem]]:
    """获取分享目录内容。"""
    try:
        data = await share_service.list_shared_files(
            db=db,
            share_token=x_share_token,
            parent_id=parent_id,
        )
    except (ShareServiceError, FileServiceError) as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

    return ResponseSchema[list[SharedFileListItem]](code=200, message="获取成功", data=data)


@router.post("/save", response_model=ResponseSchema[ShareSaveData])
async def save_shared_files_to_my_drive(
    request: ShareSaveRequest,
    x_share_token: str = Header(..., alias="X-Share-Token"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ResponseSchema[ShareSaveData]:
    """一键转存分享资源到当前用户网盘。"""
    try:
        saved_count = await share_service.save_to_my_drive(
            db=db,
            current_user=current_user,
            share_token=x_share_token,
            source_file_ids=request.source_file_ids,
            target_parent_id=request.target_parent_id,
        )
    except (ShareServiceError, FileServiceError) as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

    return ResponseSchema[ShareSaveData](
        code=200,
        message=f"成功保存 {saved_count} 个文件到您的网盘",
        data=ShareSaveData(saved_count=saved_count),
    )
