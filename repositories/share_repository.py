"""分享链接仓储。"""

from typing import Literal, Optional

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from models.file_nodes import FileNode
from models.share_links import ShareLink
from repositories.base_repository import BaseRepository


class ShareRepository(BaseRepository[ShareLink]):
    """分享链接数据访问层。"""

    def __init__(self):
        super().__init__(ShareLink)

    async def share_key_exists(self, db: AsyncSession, *, share_key: str) -> bool:
        """检查分享口令是否已存在。"""
        result = await db.execute(
            select(ShareLink.id).where(ShareLink.share_key == share_key).limit(1)
        )
        return result.scalar_one_or_none() is not None

    async def create_share_link(self, db: AsyncSession, *, share_data: dict) -> ShareLink:
        """创建分享链接记录。"""
        share = ShareLink(**share_data)
        db.add(share)
        await db.flush()
        await db.refresh(share)
        return share

    async def get_share_by_key(self, db: AsyncSession, *, share_key: str) -> Optional[ShareLink]:
        """按 share_key 查询分享记录。"""
        result = await db.execute(
            select(ShareLink).where(ShareLink.share_key == share_key)
        )
        return result.scalars().first()

    async def get_share_by_id(self, db: AsyncSession, *, share_id: int) -> Optional[ShareLink]:
        """按主键查询分享记录。"""
        result = await db.execute(
            select(ShareLink).where(ShareLink.id == share_id)
        )
        return result.scalars().first()

    async def list_shares_by_ids(self, db: AsyncSession, *, share_ids: list[int]) -> list[ShareLink]:
        """鎸?ID 鍒楄〃鏌ヨ鍒嗕韩璁板綍銆?"""
        if not share_ids:
            return []

        result = await db.execute(
            select(ShareLink).where(ShareLink.id.in_(share_ids))
        )
        return list(result.scalars().all())

    async def mark_shares_cancelled(
        self,
        db: AsyncSession,
        *,
        share_ids: list[int],
        user_id: int,
    ) -> None:
        """灏嗘寚瀹氱敤鎴风殑鍒嗕韩璁板綍鏍囪涓哄凡鍙栨秷銆?"""
        if not share_ids:
            return

        await db.execute(
            update(ShareLink)
            .where(
                ShareLink.id.in_(share_ids),
                ShareLink.user_id == user_id,
            )
            .values(is_cancelled=True)
        )

    async def list_user_shares(
        self,
        db: AsyncSession,
        *,
        user_id: int,
        skip: int,
        limit: int,
        sort_by: Literal["name", "view_count", "save_count", "created_at"] = "created_at",
        order: Literal["asc", "desc"] = "desc",
    ) -> list[dict[str, object]]:
        """鍒嗛〉鏌ヨ褰撳墠鐢ㄦ埛鍒涘缓鐨勫垎浜褰曘€?"""
        sort_columns = {
            "name": FileNode.name,
            "view_count": ShareLink.view_count,
            "save_count": ShareLink.save_count,
            "created_at": ShareLink.created_at,
        }
        sort_column = sort_columns[sort_by]
        sort_clause = sort_column.asc() if order == "asc" else sort_column.desc()

        result = await db.execute(
            select(
                ShareLink.id.label("id"),
                ShareLink.share_key.label("share_key"),
                ShareLink.file_id.label("file_id"),
                ShareLink.view_count.label("view_count"),
                ShareLink.save_count.label("save_count"),
                ShareLink.expire_at.label("expire_at"),
                ShareLink.is_cancelled.label("is_cancelled"),
                ShareLink.created_at.label("created_at"),
                FileNode.name.label("name"),
                FileNode.is_folder.label("is_folder"),
            )
            .join(FileNode, FileNode.id == ShareLink.file_id)
            .where(ShareLink.user_id == user_id)
            .order_by(sort_clause, ShareLink.id.desc())
            .offset(skip)
            .limit(limit)
        )
        return [dict(row) for row in result.mappings().all()]

    async def count_user_shares(self, db: AsyncSession, *, user_id: int) -> int:
        """缁熻褰撳墠鐢ㄦ埛鍒涘缓鐨勫垎浜褰曟暟閲忋€?"""
        result = await db.execute(
            select(func.count(ShareLink.id)).where(ShareLink.user_id == user_id)
        )
        return int(result.scalar_one() or 0)

    async def increase_save_count(self, db: AsyncSession, *, share_id: int, step: int = 1) -> None:
        """转存成功后递增分享统计。"""
        await db.execute(
            update(ShareLink)
            .where(ShareLink.id == share_id)
            .values(save_count=ShareLink.save_count + step)
        )


share_repository = ShareRepository()
