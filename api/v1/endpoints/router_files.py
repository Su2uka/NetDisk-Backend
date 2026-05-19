"""常规文件与目录管理接口。"""

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from api.v1.dependencies import get_current_user
from core.database import get_db
from models.user import User
from schemas import ResponseSchema
from schemas.file import (
    DownloadTreeData,
    FileByCategoryData,
    FileDownloadUrlData,
    FileListData,
    FileListItemData,
    FileUploadData,
    FileUploadRequest,
    FolderCreateData,
    FolderCreateRequest,
    FolderPathData,
    TrashMoveData,
)
from services.file_service import FileServiceError, file_service

router = APIRouter(prefix="/api/v1/files", tags=["文件与目录管理"])


@router.post("/upload", response_model=ResponseSchema[FileUploadData], status_code=status.HTTP_201_CREATED)
async def upload_file(
    request: FileUploadRequest = Depends(),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ResponseSchema[FileUploadData]:
    """上传文件（表单上传，支持秒传）。"""
    try:
        new_file = await file_service.upload_file(
            db=db,
            current_user=current_user,
            file=request.file,
            parent_id=request.parent_id,
            file_hash=request.file_hash,
        )
    except FileServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

    # HTTP 201 表示资源创建成功；业务层 code 保持 200 兼容现有前端协议。
    return ResponseSchema[FileUploadData](code=200, message="上传成功", data=new_file)


@router.post("/folder", response_model=ResponseSchema[FolderCreateData], status_code=status.HTTP_201_CREATED)
async def create_folder(
    request: FolderCreateRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ResponseSchema[FolderCreateData]:
    """新建文件夹"""
    try:
        folder = await file_service.create_folder(
            db=db,
            current_user=current_user,
            name=request.name,
            parent_id=request.parent_id,
        )
    except FileServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

    return ResponseSchema[FolderCreateData](code=200, message="创建成功", data=folder)


@router.get("/list", response_model=ResponseSchema[FileListData])
async def list_files(
    parent_id: int | None = Query(default=None),
    sort_by: Literal["name", "created_at", "updated_at", "size"] = Query(default="created_at"),
    order: Literal["asc", "desc"] = Query(default="desc"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ResponseSchema[FileListData]:
    """获取指定目录下的文件和文件夹列表。"""
    try:
        result = await file_service.list_files(
            db=db,
            current_user=current_user,
            parent_id=parent_id,
            sort_by=sort_by,
            order=order,
            page=page,
            page_size=page_size,
        )
    except FileServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

    data = FileListData(
        files=[FileListItemData(**item) for item in result["files"]],
        has_more=bool(result["has_more"]),
        total=int(result["total"]),
    )
    return ResponseSchema[FileListData](code=200, message="获取文件列表成功", data=data)


@router.get("/by-category", response_model=ResponseSchema[FileByCategoryData])
async def get_files_by_category(
    category: str = Query(..., min_length=1),
    ext: str | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ResponseSchema[FileByCategoryData]:
    """按文件分类检索当前用户文件，支持按扩展名二次筛选。"""
    try:
        result = await file_service.get_files_by_category(
            db=db,
            current_user=current_user,
            category=category,
            ext=ext,
        )
    except FileServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

    return ResponseSchema[FileByCategoryData](
        code=200,
        message="获取分类文件成功",
        data=result,
    )


@router.get("/{folder_id}/path", response_model=ResponseSchema[FolderPathData])
async def get_folder_path(
    folder_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ResponseSchema[FolderPathData]:
    """获取目录面包屑路径，顺序为 [根目录, ..., 当前目录]。"""
    try:
        result = await file_service.get_folder_path(
            db=db,
            current_user=current_user,
            folder_id=folder_id,
        )
    except FileServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

    return ResponseSchema[FolderPathData](
        code=200,
        message="获取路径成功",
        data=result,
    )


@router.get("/{file_id}/download_url", response_model=ResponseSchema[FileDownloadUrlData])
async def get_download_url(
    file_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ResponseSchema[FileDownloadUrlData]:
    """获取单文件下载直链（带鉴权与 1 小时有效期）。"""
    try:
        result = await file_service.get_download_url(
            db=db,
            current_user=current_user,
            file_id=file_id,
        )
    except FileServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

    return ResponseSchema[FileDownloadUrlData](
        code=200,
        message="获取成功",
        data=result,
    )


@router.get("/{folder_id}/download_tree", response_model=ResponseSchema[DownloadTreeData])
async def get_download_tree(
    folder_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ResponseSchema[DownloadTreeData]:
    """获取文件夹打包下载树（仅包含文件，不包含文件夹本身）。"""
    try:
        result = await file_service.get_download_tree(
            db=db,
            current_user=current_user,
            folder_id=folder_id,
        )
    except FileServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

    return ResponseSchema[DownloadTreeData](
        code=200,
        message="获取成功",
        data=result,
    )


@router.delete("/{file_id}/trash", response_model=ResponseSchema[TrashMoveData])
async def move_to_trash(
    file_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ResponseSchema[TrashMoveData]:
    """将文件或文件夹移入回收站（软删除）。"""
    try:
        result = await file_service.move_to_trash(
            db=db,
            current_user=current_user,
            file_id=file_id,
        )
    except FileServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

    return ResponseSchema[TrashMoveData](
        code=200,
        message="移入回收站成功",
        data=result,
    )
