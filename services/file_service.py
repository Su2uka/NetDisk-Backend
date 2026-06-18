"""文件服务门面：聚合 core/trash/multipart 三个子服务。"""

from typing import Literal

from fastapi import UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from exceptions import FileServiceError
from models.file_nodes import FileNode
from models.user import User
from repositories.file_repository import file_repository
from schemas.file import (
    DownloadTreeData,
    FileByCategoryData,
    FileDownloadUrlData,
    FileListData,
    FilePreviewUrlData,
    FileSearchData,
    FolderPathData,
    MultipartAbortData,
    MultipartCompleteData,
    MultipartCompletePartRequest,
    MultipartInitData,
    PermanentDeleteData,
    RestoreData,
    TrashClearData,
    TrashListData,
    TrashMoveData,
    TrashRestoreAllData,
)
from services.core_file_service import CoreFileService
from services.multipart_service import MultipartService
from services.trash_service import TrashService


class FileService:
    """保持既有接口不变的统一门面。"""

    def __init__(self):
        self.repository = file_repository
        self.core = CoreFileService(repository=self.repository)
        self.trash = TrashService(repository=self.repository, core_file_service=self.core)
        self.multipart = MultipartService(repository=self.repository, core_file_service=self.core)

    async def get_files_by_category(
        self,
        *,
        db: AsyncSession,
        current_user: User,
        category: str,
        ext: str | None,
    ) -> FileByCategoryData:
        return await self.core.get_files_by_category(
            db=db,
            current_user=current_user,
            category=category,
            ext=ext,
        )

    async def search_files(
        self,
        *,
        db: AsyncSession,
        current_user: User,
        keyword: str,
        include_folders: bool,
        sort_by: Literal["name", "created_at", "updated_at", "size"] = "updated_at",
        order: Literal["asc", "desc"] = "desc",
        page: int = 1,
        page_size: int = 20,
    ) -> FileSearchData:
        return await self.core.search_files(
            db=db,
            current_user=current_user,
            keyword=keyword,
            include_folders=include_folders,
            sort_by=sort_by,
            order=order,
            page=page,
            page_size=page_size,
        )

    async def upload_file(
        self,
        *,
        db: AsyncSession,
        current_user: User,
        file: UploadFile,
        parent_id: int | None,
        file_hash: str,
    ) -> FileNode:
        return await self.core.upload_file(
            db=db,
            current_user=current_user,
            file=file,
            parent_id=parent_id,
            file_hash=file_hash,
        )

    async def rename_file(
        self,
        *,
        db: AsyncSession,
        current_user: User,
        file_id: int,
        new_name: str,
    ) -> FileNode:
        return await self.core.rename_file(
            db=db,
            current_user=current_user,
            file_id=file_id,
            new_name=new_name,
        )

    async def init_multipart_upload(
        self,
        *,
        db: AsyncSession,
        current_user: User,
        file_name: str,
        file_size: int,
        total_parts: int,
        file_hash: str,
        parent_id: int | str | None,
        upload_id: str | None,
    ) -> MultipartInitData:
        return await self.multipart.init_multipart_upload(
            db=db,
            current_user=current_user,
            file_name=file_name,
            file_size=file_size,
            total_parts=total_parts,
            file_hash=file_hash,
            parent_id=parent_id,
            upload_id=upload_id,
        )

    async def complete_multipart_upload(
        self,
        *,
        db: AsyncSession,
        current_user: User,
        upload_id: str,
        parts: list[MultipartCompletePartRequest],
    ) -> MultipartCompleteData:
        return await self.multipart.complete_multipart_upload(
            db=db,
            current_user=current_user,
            upload_id=upload_id,
            parts=parts,
        )

    async def abort_multipart_upload(
        self,
        *,
        db: AsyncSession,
        current_user: User,
        upload_id: str,
    ) -> MultipartAbortData:
        return await self.multipart.abort_multipart_upload(
            db=db,
            current_user=current_user,
            upload_id=upload_id,
        )

    async def create_folder(
        self,
        *,
        db: AsyncSession,
        current_user: User,
        name: str,
        parent_id: int | None,
    ) -> FileNode:
        return await self.core.create_folder(
            db=db,
            current_user=current_user,
            name=name,
            parent_id=parent_id,
        )

    async def get_folder_path(
        self,
        *,
        db: AsyncSession,
        current_user: User,
        folder_id: int,
    ) -> FolderPathData:
        return await self.core.get_folder_path(
            db=db,
            current_user=current_user,
            folder_id=folder_id,
        )

    async def list_files(
        self,
        *,
        db: AsyncSession,
        current_user: User,
        parent_id: int | None,
        sort_by: Literal["name", "created_at", "updated_at", "size"] = "created_at",
        order: Literal["asc", "desc"] = "desc",
        page: int = 1,
        page_size: int = 50,
    ) -> FileListData:
        return await self.core.list_files(
            db=db,
            current_user=current_user,
            parent_id=parent_id,
            sort_by=sort_by,
            order=order,
            page=page,
            page_size=page_size,
        )

    async def list_trash_files(
        self,
        *,
        db: AsyncSession,
        current_user: User,
        skip: int = 0,
        limit: int = 50,
    ) -> TrashListData:
        return await self.trash.list_trash_files(
            db=db,
            current_user=current_user,
            skip=skip,
            limit=limit,
        )

    async def move_to_trash(
        self,
        *,
        db: AsyncSession,
        current_user: User,
        file_id: int,
    ) -> TrashMoveData:
        return await self.trash.move_to_trash(
            db=db,
            current_user=current_user,
            file_id=file_id,
        )

    async def restore_from_trash(
        self,
        *,
        db: AsyncSession,
        current_user: User,
        file_id: int,
    ) -> RestoreData:
        return await self.trash.restore_from_trash(
            db=db,
            current_user=current_user,
            file_id=file_id,
        )

    async def permanent_delete(
        self,
        *,
        db: AsyncSession,
        current_user: User,
        file_id: int,
    ) -> PermanentDeleteData:
        return await self.trash.permanent_delete(
            db=db,
            current_user=current_user,
            file_id=file_id,
        )

    async def clear_trash(
        self,
        *,
        db: AsyncSession,
        current_user: User,
    ) -> TrashClearData:
        return await self.trash.clear_trash(
            db=db,
            current_user=current_user,
        )

    async def restore_all_from_trash(
        self,
        *,
        db: AsyncSession,
        current_user: User,
    ) -> TrashRestoreAllData:
        return await self.trash.restore_all_from_trash(
            db=db,
            current_user=current_user,
        )

    async def get_download_url(
        self,
        *,
        db: AsyncSession,
        current_user: User,
        file_id: int,
    ) -> FileDownloadUrlData:
        return await self.core.get_download_url(
            db=db,
            current_user=current_user,
            file_id=file_id,
        )

    async def get_preview_url(
        self,
        *,
        db: AsyncSession,
        current_user: User,
        file_id: int,
    ) -> FilePreviewUrlData:
        return await self.core.get_preview_url(
            db=db,
            current_user=current_user,
            file_id=file_id,
        )

    async def get_download_tree(
        self,
        *,
        db: AsyncSession,
        current_user: User,
        folder_id: int,
    ) -> DownloadTreeData:
        return await self.core.get_download_tree(
            db=db,
            current_user=current_user,
            folder_id=folder_id,
        )


file_service = FileService()

__all__ = ["FileService", "FileServiceError", "file_service"]
