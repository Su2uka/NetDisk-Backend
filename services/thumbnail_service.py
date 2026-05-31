"""Thumbnail generation service."""

from io import BytesIO
from pathlib import Path

from fastapi import status
from PIL import Image, UnidentifiedImageError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from core.config import get_settings
from core.minio_client import minio_client
from exceptions import FileNotFoundOrDeniedError, FileServiceError
from models.user import User
from repositories.file_repository import FileRepository, file_repository

settings = get_settings()


class ThumbnailService:
    """Generate and cache WebP thumbnails for image files."""

    SUPPORTED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".tiff", ".tif"}
    CACHE_DIR = Path("data/thumbnails")
    MAX_ORIGINAL_BYTES = settings.THUMBNAIL_MAX_ORIGINAL_BYTES
    WEBP_QUALITY = 85

    def __init__(self, repository: FileRepository = file_repository):
        self.repository = repository

    def _cache_path(self, *, file_id: int, file_hash: str | None, size: int) -> Path:
        self.CACHE_DIR.mkdir(parents=True, exist_ok=True)
        cache_key = file_hash or f"file-{file_id}"
        return self.CACHE_DIR / f"{file_id}_{cache_key}_{size}.webp"

    @staticmethod
    def _read_minio_object(object_key: str) -> bytes:
        response = minio_client.get_object(settings.MINIO_BUCKET, object_key)
        try:
            return response.read()
        finally:
            response.close()
            response.release_conn()

    def _generate_thumbnail(self, *, source_bytes: bytes, cache_path: Path, size: int) -> None:
        try:
            with Image.open(BytesIO(source_bytes)) as image:
                if image.mode not in ("RGB", "RGBA"):
                    image = image.convert("RGBA")
                image.thumbnail((size, size), Image.Resampling.LANCZOS)
                image.save(cache_path, format="WEBP", quality=self.WEBP_QUALITY)
        except UnidentifiedImageError as exc:
            raise FileServiceError(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="文件不存在或不是图片格式",
            ) from exc
        except Exception as exc:
            raise FileServiceError(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="生成缩略图失败",
            ) from exc

    async def get_thumbnail_path(
        self,
        *,
        db: AsyncSession,
        current_user: User,
        file_id: int,
        size: int,
    ) -> Path:
        node = await self.repository.get_user_file_node_by_id(
            db,
            file_id=file_id,
            user_id=int(current_user.id),
        )
        if node is None:
            raise FileNotFoundOrDeniedError()
        if bool(node.is_folder):
            raise FileServiceError(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="文件不存在或不是图片格式",
            )

        ext = Path(str(node.name)).suffix.lower()
        if ext not in self.SUPPORTED_EXTENSIONS:
            raise FileServiceError(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="文件不存在或不是图片格式",
            )
        if not node.minio_obj_key:
            raise FileNotFoundOrDeniedError()
        if int(node.size or 0) > self.MAX_ORIGINAL_BYTES:
            raise FileServiceError(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="图片过大，暂不生成缩略图",
            )

        cache_path = self._cache_path(
            file_id=int(node.id),
            file_hash=str(node.file_hash) if node.file_hash else None,
            size=size,
        )
        if cache_path.exists():
            return cache_path

        try:
            source_bytes = await run_in_threadpool(self._read_minio_object, str(node.minio_obj_key))
        except FileServiceError:
            raise
        except Exception as exc:
            raise FileServiceError(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="原始文件丢失",
            ) from exc

        await run_in_threadpool(
            self._generate_thumbnail,
            source_bytes=source_bytes,
            cache_path=cache_path,
            size=size,
        )
        return cache_path


thumbnail_service = ThumbnailService()
