"""常规文件与目录管理接口。"""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from fastapi.responses import FileResponse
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
    FilePreviewUrlData,
    FileSearchData,
    FileUploadData,
    FileUploadRequest,
    FolderCreateData,
    FolderCreateRequest,
    FolderPathData,
    TrashMoveData,
    FileRenameRequest,
    FileRenameData
)
from schemas.query import FileListQuery, FileSearchQuery
from services.file_service import file_service
from services.thumbnail_service import thumbnail_service

router = APIRouter(prefix="/files", tags=["文件与目录管理"])


@router.post("/upload", response_model=ResponseSchema[FileUploadData], status_code=status.HTTP_201_CREATED)
async def upload_file(
    request: FileUploadRequest = Depends(),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ResponseSchema[FileUploadData]:
    """上传文件（表单上传，支持秒传）。"""
    new_file = await file_service.upload_file(
        db=db,
        current_user=current_user,
        file=request.file,
        parent_id=request.parent_id,
        file_hash=request.file_hash,
    )
    # HTTP 201 表示资源创建成功；业务层 code 保持 200 兼容现有前端协议。
    return ResponseSchema[FileUploadData](code=200, message="上传成功", data=new_file)


@router.post("/folder", response_model=ResponseSchema[FolderCreateData], status_code=status.HTTP_201_CREATED)
async def create_folder(
    request: FolderCreateRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ResponseSchema[FolderCreateData]:
    """新建文件夹"""
    folder = await file_service.create_folder(
        db=db,
        current_user=current_user,
        name=request.name,
        parent_id=request.parent_id,
    )

    return ResponseSchema[FolderCreateData](code=200, message="创建成功", data=folder)


@router.get("/list", response_model=ResponseSchema[FileListData])
async def list_files(
    query: Annotated[FileListQuery, Query()],
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ResponseSchema[FileListData]:
    """获取指定目录下的文件和文件夹列表。"""
    data = await file_service.list_files(
        db=db,
        current_user=current_user,
        parent_id=query.parent_id,
        sort_by=query.sort_by,
        order=query.order,
        page=query.page,
        page_size=query.page_size,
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
    result = await file_service.get_files_by_category(
        db=db,
        current_user=current_user,
        category=category,
        ext=ext,
    )

    return ResponseSchema[FileByCategoryData](
        code=200,
        message="获取分类文件成功",
        data=result,
    )

@router.get("/search", response_model=ResponseSchema[FileSearchData])
async def search_files(
    query: Annotated[FileSearchQuery, Query()],
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ResponseSchema[FileSearchData]:
    """按文件名搜索当前用户未删除的文件和文件夹。"""
    result = await file_service.search_files(
        db=db,
        current_user=current_user,
        keyword=query.keyword,
        include_folders=query.include_folders,
        sort_by=query.sort_by,
        order=query.order,
        page=query.page,
        page_size=query.page_size,
    )

    return ResponseSchema[FileSearchData](
        code=200,
        message="搜索成功",
        data=result,
    )


@router.get("/{file_id}/thumbnail")
async def get_file_thumbnail(
    file_id: int,
    size: int = Query(default=200, ge=32, le=1024),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> FileResponse:
    """获取指定图片文件的 WebP 缩略图。"""
    thumbnail_path = await thumbnail_service.get_thumbnail_path(
        db=db,
        current_user=current_user,
        file_id=file_id,
        size=size,
    )

    return FileResponse(
        path=thumbnail_path,
        media_type="image/webp",
        headers={"Cache-Control": "public, max-age=86400"},
    )


@router.get("/{folder_id}/path", response_model=ResponseSchema[FolderPathData])
async def get_folder_path(
    folder_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ResponseSchema[FolderPathData]:
    """获取目录面包屑路径，顺序为 [根目录, ..., 当前目录]。"""
    result = await file_service.get_folder_path(
        db=db,
        current_user=current_user,
        folder_id=folder_id,
    )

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
    result = await file_service.get_download_url(
        db=db,
        current_user=current_user,
        file_id=file_id,
    )

    return ResponseSchema[FileDownloadUrlData](
        code=200,
        message="获取成功",
        data=result,
    )


@router.get("/{file_id}/preview_url", response_model=ResponseSchema[FilePreviewUrlData])
async def get_preview_url(
    file_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ResponseSchema[FilePreviewUrlData]:
    """获取图片、视频、音频文件的预览直链。"""
    result = await file_service.get_preview_url(
        db=db,
        current_user=current_user,
        file_id=file_id,
    )

    return ResponseSchema[FilePreviewUrlData](
        code=200,
        message="获取预览地址成功",
        data=result,
    )


@router.get("/{folder_id}/download_tree", response_model=ResponseSchema[DownloadTreeData])
async def get_download_tree(
    folder_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ResponseSchema[DownloadTreeData]:
    """获取文件夹打包下载树（仅包含文件，不包含文件夹本身）。"""
    result = await file_service.get_download_tree(
        db=db,
        current_user=current_user,
        folder_id=folder_id,
    )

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
    result = await file_service.move_to_trash(
        db=db,
        current_user=current_user,
        file_id=file_id,
    )

    return ResponseSchema[TrashMoveData](
        code=200,
        message="移入回收站成功",
        data=result,
    )


@router.put("/{file_id}/rename", response_model=ResponseSchema[FileRenameData])
async def rename_file(
    file_id: int,
    request: FileRenameRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ResponseSchema[FileRenameData]:
    """重命名文件/文件夹。"""
    updated_node = await file_service.rename_file(
        db=db,
        current_user=current_user,
        file_id=file_id,
        new_name=request.name,
    )
    return ResponseSchema[FileRenameData](
        code=200,
        message="重命名成功",
        data=FileRenameData(
            id=updated_node.id,
            name=updated_node.name,
            is_folder=bool(updated_node.is_folder),
            ext=updated_node.ext,
        )
    )
