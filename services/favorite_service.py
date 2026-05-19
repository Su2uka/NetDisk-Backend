"""收藏业务服务。"""

from datetime import datetime
from typing import Literal

from sqlalchemy.ext.asyncio import AsyncSession

from exceptions import FavoriteNotFoundError, FileNotFoundOrDeniedError
from models.user import User
from repositories.file_repository import file_repository
from schemas.favorite import (
    FavoriteBatchRemoveData,
    FavoriteBatchRemoveFailedItem,
    FavoriteFileData,
    FavoriteListData,
    FavoriteListItemData,
)


class FavoriteService:
    """处理文件/文件夹收藏相关业务。"""

    def __init__(self):
        self.repository = file_repository

    @staticmethod
    def _fmt_datetime(dt: datetime | None) -> str:
        if dt is None:
            return ""
        return dt.replace(microsecond=0).isoformat()

    async def list_favorites(
        self,
        *,
        db: AsyncSession,
        current_user: User,
        page: int,
        page_size: int,
        sort_by: Literal["name", "created_at", "updated_at", "size"] = "created_at",
        order: Literal["asc", "desc"] = "desc",
    ) -> FavoriteListData:
        skip = (page - 1) * page_size
        nodes = await self.repository.list_favorites(
            db,
            user_id=int(current_user.id),
            sort_by=sort_by,
            order=order,
            skip=skip,
            limit=page_size + 1,
        )
        has_more = len(nodes) > page_size
        page_nodes = nodes[:page_size]

        return FavoriteListData(
            files=[
                FavoriteListItemData(
                    id=int(node.id),
                    name=str(node.name),
                    is_folder=bool(node.is_folder),
                    size=int(node.size or 0),
                    parent_id=int(node.parent_id) if node.parent_id is not None else None,
                    created_at=self._fmt_datetime(node.created_at),
                    updated_at=self._fmt_datetime(node.updated_at),
                )
                for node in page_nodes
            ],
            has_more=has_more,
        )

    async def add_favorite(
        self,
        *,
        db: AsyncSession,
        current_user: User,
        file_id: int,
    ) -> tuple[FavoriteFileData, bool]:
        node = await self.repository.get_user_file_node_by_id(
            db,
            file_id=file_id,
            user_id=int(current_user.id),
        )
        if node is None:
            raise FileNotFoundOrDeniedError()

        already_starred = bool(node.is_starred)
        if not already_starred:
            await self.repository.set_favorite_status(
                db,
                user_id=int(current_user.id),
                file_id=file_id,
                is_starred=True,
            )

        return FavoriteFileData(file_id=file_id), already_starred

    async def remove_favorite(
        self,
        *,
        db: AsyncSession,
        current_user: User,
        file_id: int,
    ) -> FavoriteFileData:
        node = await self.repository.get_user_file_node_by_id(
            db,
            file_id=file_id,
            user_id=int(current_user.id),
        )
        if node is None or not bool(node.is_starred):
            raise FavoriteNotFoundError()

        await self.repository.set_favorite_status(
            db,
            user_id=int(current_user.id),
            file_id=file_id,
            is_starred=False,
        )
        return FavoriteFileData(file_id=file_id)

    async def batch_remove_favorites(
        self,
        *,
        db: AsyncSession,
        current_user: User,
        file_ids: list[int],
    ) -> FavoriteBatchRemoveData:
        removed_ids: list[int] = []
        failed: list[FavoriteBatchRemoveFailedItem] = []

        for file_id in file_ids:
            node = await self.repository.get_user_file_node_by_id(
                db,
                file_id=file_id,
                user_id=int(current_user.id),
            )
            if node is None or not bool(node.is_starred):
                failed.append(FavoriteBatchRemoveFailedItem(id=file_id, reason="该文件不在收藏中"))
                continue
            removed_ids.append(file_id)

        if removed_ids:
            await self.repository.batch_set_favorite_status(
                db,
                user_id=int(current_user.id),
                file_ids=removed_ids,
                is_starred=False,
            )

        return FavoriteBatchRemoveData(
            removed_count=len(removed_ids),
            removed_ids=removed_ids,
            failed=failed or None,
        )


favorite_service = FavoriteService()
