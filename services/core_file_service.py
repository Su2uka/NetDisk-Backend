"""核心文件业务服务。"""

from datetime import datetime, timedelta
from hashlib import file_digest
import mimetypes
from pathlib import Path
from typing import Literal
from urllib.parse import quote
from uuid import uuid4

from fastapi import UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from core.config import get_settings
from core.file_categories import ALL_KNOWN_EXTENSIONS, CATEGORY_EXTENSIONS, SECONDARY_EXTENSIONS
from core.minio_client import minio_client
from exceptions import (
    DownloadUrlGenerateFailedError,
    FileNotFoundOrDeniedError,
    FileServiceError,
    FileTransactionFailedError,
    FolderDownloadNotSupportedError,
    FolderNotFoundOrDeniedError,
    ParentFolderNotFoundError,
    PhysicalUploadFailedError,
    StorageCapacityExceededError,
)
from models.file_nodes import FileNode
from models.user import User
from repositories.file_repository import FileRepository, file_repository
from schemas.file import (
    DownloadTreeData,
    FileByCategoryData,
    FileByCategoryItemData,
    FileDownloadUrlData,
    FileListData,
    FileListItemData,
    FilePreviewUrlData,
    FileSearchData,
    FileSearchItemData,
    FolderPathData,
    FolderPathItemData,
)

settings = get_settings()

PREVIEW_EXTENSIONS: dict[str, set[str]] = {
    "image": {"jpg", "jpeg", "png", "gif", "bmp", "webp", "tiff"},
    "video": {"mp4", "webm", "mov", "m4v"},
    "audio": {"mp3", "wav", "flac", "aac", "ogg", "m4a"},
}


class CoreFileService:
    """常规文件/目录管理服务。"""

    def __init__(self, repository: FileRepository = file_repository):
        self.repository = repository

    @staticmethod
    def _build_content_disposition(filename: str) -> str:
        """构建 Content-Disposition，兼容中文文件名下载。"""
        ascii_filename = filename.encode("ascii", errors="ignore").decode("ascii")
        if not ascii_filename:
            ascii_filename = "download"

        safe_ascii_filename = ascii_filename.replace('"', "")
        encoded_utf8_filename = quote(filename, safe="")
        return (
            f"attachment; filename=\"{safe_ascii_filename}\"; "
            f"filename*=UTF-8''{encoded_utf8_filename}"
        )

    @staticmethod
    def _build_inline_content_disposition(filename: str) -> str:
        ascii_filename = filename.encode("ascii", errors="ignore").decode("ascii") or "preview"
        safe_ascii_filename = ascii_filename.replace('"', "")
        encoded_utf8_filename = quote(filename, safe="")
        return (
            f"inline; filename=\"{safe_ascii_filename}\"; "
            f"filename*=UTF-8''{encoded_utf8_filename}"
        )

    @staticmethod
    def normalize_parent_id(parent_id: int | str | None) -> int | None:
        """将请求中的 parent_id 统一转换为 int。"""
        if parent_id is None:
            return None
        if isinstance(parent_id, int):
            return parent_id

        raw = str(parent_id).strip()
        if not raw:
            return None

        if not raw.isdigit():
            raise FileServiceError(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="parent_id 格式非法，必须是目录 ID",
            )
        return int(raw)

    @staticmethod
    def build_conflict_name(name: str, idx: int, is_folder: bool) -> str:
        """生成冲突重命名候选名。"""
        if is_folder:
            return f"{name}({idx})"

        dot_index = name.rfind(".")
        if dot_index <= 0:
            return f"{name}({idx})"
        return f"{name[:dot_index]}({idx}){name[dot_index:]}"

    async def resolve_node_name_conflict(
        self,
        *,
        db: AsyncSession,
        user_id: int,
        parent_id: int | None,
        node_name: str,
        is_folder: bool,
        exclude_node_id: int | None = None,
    ) -> str:
        """按 name, name(1)... 找到目录内首个可用名称。"""
        final_name = node_name
        suffix = 0

        while await self.repository.node_name_exists_in_parent(
            db,
            user_id=user_id,
            parent_id=parent_id,
            node_name=final_name,
            exclude_node_id=exclude_node_id,
        ):
            suffix += 1
            final_name = self.build_conflict_name(node_name, suffix, is_folder)

        return final_name

    async def get_files_by_category(
        self,
        *,
        db: AsyncSession,
        current_user: User,
        category: str,
        ext: str | None,
    ) -> FileByCategoryData:
        """按文件分类检索当前用户文件，支持扩展名与 other 过滤。"""
        category_norm = category.strip().lower()
        uncategorized = category_norm == "other"
        if not uncategorized and category_norm not in CATEGORY_EXTENSIONS:
            raise FileServiceError(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="category 参数非法，仅支持 image/document/video/audio/other",
            )

        ext_norm = (ext or "").strip().lower().lstrip(".")
        extensions = ALL_KNOWN_EXTENSIONS if uncategorized else CATEGORY_EXTENSIONS[category_norm]
        if ext_norm == "other":
            if not uncategorized:
                extensions = SECONDARY_EXTENSIONS[category_norm]
            ext_norm = ""

        nodes = await self.repository.list_user_files_by_category(
            db,
            user_id=current_user.id,
            extensions=extensions,
            exclude_extensions=uncategorized,
            ext=ext_norm or None,
        )

        def _fmt_iso(dt: datetime | None) -> str:
            if dt is None:
                return ""
            return dt.replace(microsecond=0).isoformat()

        return FileByCategoryData(
            files=[
                FileByCategoryItemData(
                    id=node.id,
                    name=node.name,
                    is_folder=bool(node.is_folder),
                    size=int(node.size or 0),
                    ext=str(node.ext).lower() if node.ext else None,
                    parent_id=node.parent_id,
                    created_at=_fmt_iso(node.created_at),
                    updated_at=_fmt_iso(node.updated_at),
                )
                for node in nodes
            ]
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
        """按名称搜索当前用户未删除的文件/文件夹。"""
        keyword_norm = keyword.strip()
        if not keyword_norm:
            return FileSearchData(files=[], has_more=False, total=0)

        total = await self.repository.count_search_nodes(
            db,
            user_id=current_user.id,
            keyword=keyword_norm,
            include_folders=include_folders,
        )
        skip = (page - 1) * page_size
        nodes = await self.repository.search_nodes(
            db,
            user_id=current_user.id,
            keyword=keyword_norm,
            include_folders=include_folders,
            sort_by=sort_by,
            order=order,
            skip=skip,
            limit=page_size,
        )

        def _fmt(dt: datetime | None) -> str:
            return dt.strftime("%Y-%m-%d %H:%M:%S") if dt is not None else ""

        return FileSearchData(
            files=[
                FileSearchItemData(
                    id=node.id,
                    name=node.name,
                    parent_id=node.parent_id,
                    is_folder=bool(node.is_folder),
                    size=int(node.size or 0),
                    ext=str(node.ext).lower() if node.ext else None,
                    created_at=_fmt(node.created_at),
                    updated_at=_fmt(node.updated_at),
                )
                for node in nodes
            ],
            has_more=skip + len(nodes) < total,
            total=total,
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
        """上传文件并写入文件节点记录。"""
        await run_in_threadpool(file.file.seek, 0, 2)
        file_size = await run_in_threadpool(file.file.tell)
        await run_in_threadpool(file.file.seek, 0)

        if current_user.used_capacity + file_size > current_user.total_capacity:
            raise StorageCapacityExceededError()

        if parent_id is not None:
            parent_node = await self.repository.get_valid_parent_folder(
                db,
                parent_id=parent_id,
                user_id=current_user.id,
            )
            if parent_node is None:
                raise ParentFolderNotFoundError()

        digest = await run_in_threadpool(file_digest, file.file, "sha256")
        if digest.hexdigest() != file_hash.lower():
            raise FileServiceError(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="文件内容与 SHA-256 校验值不一致",
            )
        file_hash = digest.hexdigest()
        minio_obj_key = await self.repository.get_reusable_object_key(
            db, user_id=current_user.id, file_hash=file_hash, size=file_size
        )

        if minio_obj_key is None:
            file_suffix = Path(file.filename or "").suffix.lower()
            object_name = f"{uuid4().hex}{file_suffix}" if file_suffix else uuid4().hex
            minio_obj_key = f"{current_user.id}/{object_name}"

            try:
                await run_in_threadpool(file.file.seek, 0)
                await run_in_threadpool(
                    minio_client.put_object,
                    settings.MINIO_BUCKET,
                    minio_obj_key,
                    file.file,
                    file_size,
                    content_type=file.content_type or "application/octet-stream",
                )
            except Exception as exc:
                raise PhysicalUploadFailedError() from exc

        try:
            new_file = await self.repository.create_file_node(
                db,
                file_data={
                    "user_id": current_user.id,
                    "parent_id": parent_id,
                    "name": file.filename or "unnamed",
                    "is_folder": False,
                    "ext": Path(file.filename or "").suffix.lower().lstrip("."),
                    "size": file_size,
                    "file_hash": file_hash,
                    "minio_obj_key": minio_obj_key,
                },
            )

            updated = await self.repository.increase_user_used_capacity_atomically(
                db,
                user_id=current_user.id,
                size=file_size,
            )
            if not updated:
                raise StorageCapacityExceededError()

            return new_file
        except FileServiceError:
            raise
        except Exception as exc:
            raise FileTransactionFailedError() from exc

    async def create_folder(
        self,
        *,
        db: AsyncSession,
        current_user: User,
        name: str,
        parent_id: int | None,
    ) -> FileNode:
        """创建文件夹节点。"""
        if parent_id is not None:
            parent_node = await self.repository.get_valid_parent_folder(
                db,
                parent_id=parent_id,
                user_id=current_user.id,
            )
            if parent_node is None:
                raise ParentFolderNotFoundError()

        final_name = name
        suffix = 0
        while await self.repository.folder_name_exists_in_parent(
            db,
            user_id=current_user.id,
            parent_id=parent_id,
            folder_name=final_name,
        ):
            suffix += 1
            final_name = f"{name}({suffix})"

        try:
            return await self.repository.create_file_node(
                db,
                file_data={
                    "user_id": current_user.id,
                    "parent_id": parent_id,
                    "name": final_name,
                    "is_folder": True,
                    "ext": None,
                    "size": 0,
                    "file_hash": None,
                    "minio_obj_key": None,
                },
            )
        except Exception as exc:
            raise FileTransactionFailedError() from exc

    async def rename_file(
        self,
        *,
        db: AsyncSession,
        current_user: User,
        file_id: int,
        new_name: str,
    ) -> FileNode:
        """重命名文件/文件夹。"""
        node = await self.repository.get_user_file_node_by_id(
            db,
            file_id=file_id,
            user_id=current_user.id,
        )
        if node is None:
            raise FileNotFoundOrDeniedError()

        if node.name == new_name:
            return node

        final_name = await self.resolve_node_name_conflict(
            db=db,
            user_id=current_user.id,
            parent_id=node.parent_id,
            node_name=new_name,
            is_folder=bool(node.is_folder),
            exclude_node_id=file_id,
        )

        try:
            next_ext = None if bool(node.is_folder) else Path(final_name).suffix.lower().lstrip(".")
            await self.repository.update_node_name_and_ext(
                db,
                user_id=current_user.id,
                node_id=file_id,
                name=final_name,
                ext=next_ext,
            )
            updated_node = await self.repository.get_user_file_node_by_id(
                db, file_id=file_id, user_id=current_user.id
            )
            return updated_node
        except Exception as exc:
            raise FileTransactionFailedError() from exc

    async def get_folder_path(
        self,
        *,
        db: AsyncSession,
        current_user: User,
        folder_id: int,
    ) -> FolderPathData:
        """获取目录面包屑路径（从根目录到当前目录）。"""
        path_nodes = await self.repository.get_folder_path_by_cte(
            db,
            folder_id=folder_id,
            user_id=current_user.id,
        )
        if not path_nodes:
            raise FolderNotFoundOrDeniedError()

        return FolderPathData(
            path=[
                FolderPathItemData(
                    id=int(node["id"]),
                    name=str(node["name"]),
                )
                for node in path_nodes
            ]
        )

    @staticmethod
    def _fmt_datetime(dt: datetime | None) -> str:
        return dt.strftime("%Y-%m-%d %H:%M:%S") if dt is not None else ""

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
        """获取指定目录下的文件与文件夹列表。"""
        if parent_id is not None:
            parent_node = await self.repository.get_valid_parent_folder(
                db,
                parent_id=parent_id,
                user_id=current_user.id,
            )
            if parent_node is None:
                raise ParentFolderNotFoundError()

        total = await self.repository.count_children(
            db,
            user_id=current_user.id,
            parent_id=parent_id,
        )
        skip = (page - 1) * page_size
        nodes = await self.repository.list_children(
            db,
            user_id=current_user.id,
            parent_id=parent_id,
            sort_by=sort_by,
            order=order,
            skip=skip,
            limit=page_size,
        )

        return FileListData(
            files=[
                FileListItemData(
                    id=int(node.id),
                    name=str(node.name),
                    is_folder=bool(node.is_folder),
                    size=int(node.size or 0),
                    created_at=self._fmt_datetime(node.created_at),
                    updated_at=self._fmt_datetime(node.updated_at),
                )
                for node in nodes
            ],
            has_more=page * page_size < total,
            total=total,
        )

    async def get_download_url(
        self,
        *,
        db: AsyncSession,
        current_user: User,
        file_id: int,
    ) -> FileDownloadUrlData:
        """生成单文件临时下载直链。"""
        node = await self.repository.get_user_file_node_by_id(
            db,
            file_id=file_id,
            user_id=current_user.id,
        )
        if node is None:
            raise FileNotFoundOrDeniedError()

        if node.is_folder:
            raise FolderDownloadNotSupportedError()

        if not node.minio_obj_key:
            raise FileNotFoundOrDeniedError()

        response_headers = {
            "response-content-disposition": self._build_content_disposition(node.name or "download")
        }
        try:
            download_url = await run_in_threadpool(
                minio_client.presigned_get_object,
                settings.MINIO_BUCKET,
                node.minio_obj_key,
                expires=timedelta(hours=1),
                response_headers=response_headers,
            )
        except Exception as exc:
            raise DownloadUrlGenerateFailedError() from exc

        return FileDownloadUrlData(download_url=download_url)

    async def get_preview_url(
        self,
        *,
        db: AsyncSession,
        current_user: User,
        file_id: int,
    ) -> FilePreviewUrlData:
        """生成图片、视频、音频的临时预览直链。"""
        node = await self.repository.get_user_file_node_by_id(
            db,
            file_id=file_id,
            user_id=current_user.id,
        )
        if node is None:
            raise FileNotFoundOrDeniedError()

        if node.is_folder or not node.minio_obj_key:
            raise FileServiceError(
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                detail="仅支持预览图片、视频和音频文件",
            )

        ext = (node.ext or Path(node.name or "").suffix.lower().lstrip(".")).lower()
        media_type = next(
            (
                item_type
                for item_type, extensions in PREVIEW_EXTENSIONS.items()
                if ext in extensions
            ),
            None,
        )
        if media_type is None:
            raise FileServiceError(
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                detail="仅支持预览图片、视频和音频文件",
            )

        mime_type = mimetypes.guess_type(node.name or "")[0] or f"{media_type}/{ext}"
        response_headers = {
            "response-content-disposition": self._build_inline_content_disposition(node.name or "preview"),
            "response-content-type": mime_type,
        }
        try:
            preview_url = await run_in_threadpool(
                minio_client.presigned_get_object,
                settings.MINIO_BUCKET,
                node.minio_obj_key,
                expires=timedelta(minutes=20),
                response_headers=response_headers,
            )
        except Exception as exc:
            raise DownloadUrlGenerateFailedError() from exc

        return FilePreviewUrlData(
            preview_url=preview_url,
            media_type=media_type,
            mime_type=mime_type,
            file_name=node.name or "preview",
        )

    async def get_download_tree(
        self,
        *,
        db: AsyncSession,
        current_user: User,
        folder_id: int,
    ) -> DownloadTreeData:
        """获取文件夹打包下载树（仅文件，含相对路径）。"""
        root_folder = await self.repository.get_user_folder_node_by_id(
            db,
            folder_id=folder_id,
            user_id=current_user.id,
        )
        if root_folder is None:
            raise FolderNotFoundOrDeniedError()

        files = await self.repository.list_download_tree_files_by_cte(
            db,
            folder_id=folder_id,
            user_id=current_user.id,
        )

        return DownloadTreeData(
            root_folder_name=root_folder.name,
            files=files,
        )
