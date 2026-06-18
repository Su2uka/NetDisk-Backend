"""文件节点仓储。"""

from datetime import datetime
from typing import Literal, Optional

from sqlalchemy import String, cast, delete, func, literal, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from models.file_nodes import FileNode
from models.upload_tasks import UploadTask
from models.user import User
from repositories.base_repository import BaseRepository


class FileRepository(BaseRepository[FileNode]):
    """文件节点数据访问层。"""

    def __init__(self):
        super().__init__(FileNode)

    async def get_valid_parent_folder(
        self,
        db: AsyncSession,
        *,
        parent_id: int,
        user_id: int,
    ) -> Optional[FileNode]:
        """查询当前用户可用的父目录节点。"""
        result = await db.execute(
            select(FileNode).where(
                FileNode.id == parent_id,
                FileNode.user_id == user_id,
                FileNode.is_folder.is_(True),
                FileNode.is_deleted.is_(False),
            )
        )
        return result.scalars().first()

    async def get_user_file_node_by_id(
        self,
        db: AsyncSession,
        *,
        file_id: int,
        user_id: int,
    ) -> Optional[FileNode]:
        """按“文件ID + 用户ID + 未删除”查询单个节点，用于下载鉴权。"""
        result = await db.execute(
            select(FileNode).where(
                FileNode.id == file_id,
                FileNode.user_id == user_id,
                FileNode.is_deleted.is_(False),
            )
        )
        return result.scalars().first()

    async def get_user_node_by_id(
        self,
        db: AsyncSession,
        *,
        file_id: int,
        user_id: int,
    ) -> Optional[FileNode]:
        """按“文件ID + 用户ID”查询节点（包含已删除），用于回收站幂等校验。"""
        result = await db.execute(
            select(FileNode).where(
                FileNode.id == file_id,
                FileNode.user_id == user_id,
            )
        )
        return result.scalars().first()

    async def get_user_folder_node_by_id(
        self,
        db: AsyncSession,
        *,
        folder_id: int,
        user_id: int,
    ) -> Optional[FileNode]:
        """按“文件夹ID + 用户ID + 未删除 + is_folder=True”查询文件夹，用于下载树鉴权。"""
        result = await db.execute(
            select(FileNode).where(
                FileNode.id == folder_id,
                FileNode.user_id == user_id,
                FileNode.is_folder.is_(True),
                FileNode.is_deleted.is_(False),
            )
        )
        return result.scalars().first()

    async def list_trash_top_level_nodes(
        self,
        db: AsyncSession,
        *,
        user_id: int,
        skip: int = 0,
        limit: int | None = 50,
    ) -> list[FileNode]:
        """查询回收站顶层节点；limit=None 表示不分页。"""
        ParentNode = aliased(FileNode)

        stmt = (
            select(FileNode)
            .outerjoin(ParentNode, FileNode.parent_id == ParentNode.id)
            .where(
                FileNode.user_id == user_id,
                FileNode.is_deleted.is_(True),
                or_(
                    ParentNode.id.is_(None),
                    ParentNode.is_deleted.is_(False),
                    ParentNode.delete_batch_id != FileNode.delete_batch_id,
                ),
            )
            .order_by(FileNode.deleted_at.desc())
        )
        if skip > 0:
            stmt = stmt.offset(skip)
        if limit is not None:
            stmt = stmt.limit(limit)

        result = await db.execute(stmt)
        return list(result.scalars().all())

    async def list_expired_trash_top_level_nodes(
        self,
        db: AsyncSession,
        *,
        cutoff: datetime,
        limit: int = 100,
    ) -> list[FileNode]:
        """查询超过保留期的回收站顶层节点。"""
        ParentNode = aliased(FileNode)

        stmt = (
            select(FileNode)
            .outerjoin(ParentNode, FileNode.parent_id == ParentNode.id)
            .where(
                FileNode.is_deleted.is_(True),
                FileNode.deleted_at.is_not(None),
                FileNode.deleted_at <= cutoff,
                or_(
                    ParentNode.id.is_(None),
                    ParentNode.is_deleted.is_(False),
                    ParentNode.delete_batch_id != FileNode.delete_batch_id,
                ),
            )
            .order_by(FileNode.deleted_at.asc(), FileNode.id.asc())
            .limit(limit)
        )

        result = await db.execute(stmt)
        return list(result.scalars().all())

    async def list_all_deleted_nodes_by_user(
        self,
        db: AsyncSession,
        *,
        user_id: int,
    ) -> list[FileNode]:
        """查询当前用户回收站中的全部节点（用于一键清空回收站）。"""
        # 这里不做 CTE，不分层级，直接圈定“当前用户 + is_deleted=True”的全局死亡名单。
        result = await db.execute(
            select(FileNode).where(
                FileNode.user_id == user_id,
                FileNode.is_deleted.is_(True),
            )
        )
        return list(result.scalars().all())

    async def list_download_tree_files_by_cte(
        self,
        db: AsyncSession,
        *,
        folder_id: int,
        user_id: int,
    ) -> list[dict[str, object]]:
        """使用递归 CTE 拉平目录树，仅返回真实文件及其相对路径。"""
        # Base Case:
        # 以“目标文件夹的直接子节点”作为递归起点，relative_path 初始为当前节点名称。
        base_stmt = select(
            FileNode.id.label("id"),
            FileNode.parent_id.label("parent_id"),
            FileNode.name.label("name"),
            FileNode.is_folder.label("is_folder"),
            FileNode.is_deleted.label("is_deleted"),
            FileNode.size.label("size"),
            cast(FileNode.name, String(2048)).label("relative_path"),
        ).where(
            FileNode.parent_id == folder_id,
            FileNode.user_id == user_id,
            FileNode.is_deleted.is_(False),
        )

        download_tree_cte = base_stmt.cte(name="download_tree_cte", recursive=True)

        # Recursive Case:
        # 将 file_nodes 与“上一层 CTE 结果”做 JOIN，继续向下查找子节点。
        # 路径拼接:
        # 使用 CONCAT(父级 relative_path, '/', 当前 name) 生成从根文件夹开始的完整相对路径。
        recursive_stmt = select(
            FileNode.id.label("id"),
            FileNode.parent_id.label("parent_id"),
            FileNode.name.label("name"),
            FileNode.is_folder.label("is_folder"),
            FileNode.is_deleted.label("is_deleted"),
            FileNode.size.label("size"),
            cast(
                func.concat(download_tree_cte.c.relative_path, literal("/"), FileNode.name),
                String(2048),
            ).label("relative_path"),
        ).join(
            download_tree_cte,
            FileNode.parent_id == download_tree_cte.c.id,
        ).where(
            FileNode.user_id == user_id,
            FileNode.is_deleted.is_(False),
        )

        # union_all 的作用：
        # 把“当前层（CTE 已有结果）”与“下一层（recursive_stmt 新查出的结果）”不断累加，
        # 直到没有新行产生，MySQL 递归 CTE 自动停止。
        download_tree_cte = download_tree_cte.union_all(recursive_stmt)

        # 最终只保留真实文件（is_folder=False）且未删除记录，返回前端下载队列所需字段。
        final_stmt = (
            select(
                download_tree_cte.c.id.label("file_id"),
                download_tree_cte.c.relative_path.label("relative_path"),
                download_tree_cte.c.size.label("size"),
            )
            .where(
                download_tree_cte.c.is_folder.is_(False),
                download_tree_cte.c.is_deleted.is_(False),
            )
            .order_by(download_tree_cte.c.relative_path.asc(), download_tree_cte.c.id.asc())
        )

        result = await db.execute(final_stmt)
        rows = result.mappings().all()
        return [
            {
                "file_id": int(row["file_id"]),
                "relative_path": str(row["relative_path"]),
                "size": int(row["size"] or 0),
            }
            for row in rows
        ]

    async def get_folder_path_by_cte(
        self,
        db: AsyncSession,
        *,
        folder_id: int,
        user_id: int,
    ) -> list[dict[str, object]]:
        """使用自底向上递归 CTE 查询目录面包屑路径。"""
        # Base Case:
        # 从目标目录自身开始，只允许当前用户且未删除的目录节点进入递归。
        # depth=0 表示“当前目录”，后续每向上一层 depth + 1。
        base_stmt = select(
            FileNode.id.label("id"),
            FileNode.parent_id.label("parent_id"),
            FileNode.name.label("name"),
            literal(0).label("depth"),
        ).where(
            FileNode.id == folder_id,
            FileNode.user_id == user_id,
            FileNode.is_deleted.is_(False),
            FileNode.is_folder.is_(True),
        )

        folder_path_cte = base_stmt.cte(name="folder_path_cte", recursive=True)

        # Recursive Case:
        # 反向递归：用“当前节点的 parent_id”去匹配真实表中的 id，从而不断向上追溯父目录。
        # 同时 depth 递增，用于最终按 depth.desc() 排序得到 [根,...,当前] 顺序。
        recursive_stmt = select(
            FileNode.id.label("id"),
            FileNode.parent_id.label("parent_id"),
            FileNode.name.label("name"),
            (folder_path_cte.c.depth + 1).label("depth"),
        ).join(
            folder_path_cte,
            FileNode.id == folder_path_cte.c.parent_id,
        ).where(
            FileNode.user_id == user_id,
            FileNode.is_deleted.is_(False),
            FileNode.is_folder.is_(True),
        )

        folder_path_cte = folder_path_cte.union_all(recursive_stmt)

        # depth 越大表示越接近根目录；降序后即得到前端面包屑所需顺序。
        final_stmt = (
            select(folder_path_cte.c.id, folder_path_cte.c.name)
            .order_by(folder_path_cte.c.depth.desc(), folder_path_cte.c.id.asc())
        )

        result = await db.execute(final_stmt)
        rows = result.mappings().all()
        return [{"id": int(row["id"]), "name": str(row["name"])} for row in rows]

    async def list_alive_subtree_ids_by_cte(
        self,
        db: AsyncSession,
        *,
        file_id: int,
        user_id: int,
    ) -> list[int]:
        """递归 CTE 查询“本次待删除节点池”（仅包含当前仍存活节点）。"""
        # Base Case:
        # 只允许从“当前用户且未删除”的目标根节点开始，保证批次入口干净。
        base_stmt = select(
            FileNode.id.label("id"),
        ).where(
            FileNode.id == file_id,
            FileNode.user_id == user_id,
            FileNode.is_deleted.is_(False),
        )

        trash_tree_cte = base_stmt.cte(name="trash_tree_cte", recursive=True)

        # Recursive Case:
        # 继续向下扩展子孙节点，递归时强制 is_deleted=False，
        # 这样会自动截断历史已删除子树，避免覆盖旧 delete_batch_id / deleted_at。
        recursive_stmt = select(
            FileNode.id.label("id"),
        ).join(
            trash_tree_cte,
            FileNode.parent_id == trash_tree_cte.c.id,
        ).where(
            FileNode.user_id == user_id,
            FileNode.is_deleted.is_(False),
        )

        trash_tree_cte = trash_tree_cte.union_all(recursive_stmt)

        result = await db.execute(
            select(trash_tree_cte.c.id).order_by(trash_tree_cte.c.id.asc())
        )
        return [int(node_id) for node_id in result.scalars().all()]

    async def is_node_in_subtree_by_cte(
        self,
        db: AsyncSession,
        *,
        root_id: int,
        node_id: int,
        user_id: int,
    ) -> bool:
        """校验 node_id 是否位于 root_id 子树内（含根节点本身）。"""
        # Base Case:
        # 根节点必须属于该用户且未删除，防止跨用户/回收站节点混入分享浏览路径。
        base_stmt = select(
            FileNode.id.label("id"),
        ).where(
            FileNode.id == root_id,
            FileNode.user_id == user_id,
            FileNode.is_deleted.is_(False),
        )

        subtree_cte = base_stmt.cte(name="subtree_verify_cte", recursive=True)

        # Recursive Case:
        # 从根向下遍历所有后代节点，限定同用户且未删除。
        recursive_stmt = select(
            FileNode.id.label("id"),
        ).join(
            subtree_cte,
            FileNode.parent_id == subtree_cte.c.id,
        ).where(
            FileNode.user_id == user_id,
            FileNode.is_deleted.is_(False),
        )

        subtree_cte = subtree_cte.union_all(recursive_stmt)

        result = await db.execute(
            select(subtree_cte.c.id).where(subtree_cte.c.id == node_id).limit(1)
        )
        return result.scalar_one_or_none() is not None

    async def list_subtree_nodes_by_cte(
        self,
        db: AsyncSession,
        *,
        root_id: int,
        user_id: int,
    ) -> list[dict[str, object]]:
        """递归查询 root_id 子树的全部节点，返回克隆所需字段。"""
        # Base Case:
        # 从根节点自身开始，depth=0 方便后续按层克隆（父先子后）。
        base_stmt = select(
            FileNode.id.label("id"),
            FileNode.parent_id.label("parent_id"),
            FileNode.name.label("name"),
            FileNode.is_folder.label("is_folder"),
            FileNode.ext.label("ext"),
            FileNode.size.label("size"),
            FileNode.file_hash.label("file_hash"),
            FileNode.minio_obj_key.label("minio_obj_key"),
            literal(0).label("depth"),
        ).where(
            FileNode.id == root_id,
            FileNode.user_id == user_id,
            FileNode.is_deleted.is_(False),
        )

        subtree_cte = base_stmt.cte(name="clone_subtree_cte", recursive=True)

        # Recursive Case:
        # 继续展开子孙节点，并在每层 depth + 1。
        recursive_stmt = select(
            FileNode.id.label("id"),
            FileNode.parent_id.label("parent_id"),
            FileNode.name.label("name"),
            FileNode.is_folder.label("is_folder"),
            FileNode.ext.label("ext"),
            FileNode.size.label("size"),
            FileNode.file_hash.label("file_hash"),
            FileNode.minio_obj_key.label("minio_obj_key"),
            (subtree_cte.c.depth + 1).label("depth"),
        ).join(
            subtree_cte,
            FileNode.parent_id == subtree_cte.c.id,
        ).where(
            FileNode.user_id == user_id,
            FileNode.is_deleted.is_(False),
        )

        subtree_cte = subtree_cte.union_all(recursive_stmt)

        result = await db.execute(
            select(
                subtree_cte.c.id,
                subtree_cte.c.parent_id,
                subtree_cte.c.name,
                subtree_cte.c.is_folder,
                subtree_cte.c.ext,
                subtree_cte.c.size,
                subtree_cte.c.file_hash,
                subtree_cte.c.minio_obj_key,
                subtree_cte.c.depth,
            ).order_by(subtree_cte.c.depth.asc(), subtree_cte.c.id.asc())
        )
        rows = result.mappings().all()
        return [
            {
                "id": int(row["id"]),
                "parent_id": int(row["parent_id"]) if row["parent_id"] is not None else None,
                "name": str(row["name"]),
                "is_folder": bool(row["is_folder"]),
                "ext": str(row["ext"]) if row["ext"] is not None else None,
                "size": int(row["size"] or 0),
                "file_hash": str(row["file_hash"]) if row["file_hash"] is not None else None,
                "minio_obj_key": str(row["minio_obj_key"]) if row["minio_obj_key"] is not None else None,
                "depth": int(row["depth"] or 0),
            }
            for row in rows
        ]

    async def list_deleted_subtree_ids_by_cte(
        self,
        db: AsyncSession,
        *,
        file_id: int,
        user_id: int,
    ) -> list[int]:
        """递归查询“回收站根节点 + 所有子孙节点”的ID集合，用于彻底删除。"""
        # Base Case:
        # 入口节点必须属于当前用户，且已经在回收站中（is_deleted=True）。
        base_stmt = select(
            FileNode.id.label("id"),
        ).where(
            FileNode.id == file_id,
            FileNode.user_id == user_id,
            FileNode.is_deleted.is_(True),
        )

        purge_tree_cte = base_stmt.cte(name="purge_tree_cte", recursive=True)

        # Recursive Case:
        # 一旦根节点满足“在回收站中”，其子孙节点全部纳入彻底删除名单。
        recursive_stmt = select(
            FileNode.id.label("id"),
        ).join(
            purge_tree_cte,
            FileNode.parent_id == purge_tree_cte.c.id,
        ).where(
            FileNode.user_id == user_id,
        )

        purge_tree_cte = purge_tree_cte.union_all(recursive_stmt)

        result = await db.execute(
            select(purge_tree_cte.c.id).order_by(purge_tree_cte.c.id.asc())
        )
        return [int(node_id) for node_id in result.scalars().all()]

    async def sum_file_size_by_ids(self, db: AsyncSession, *, node_ids: list[int]) -> int:
        """统计待彻底删除节点中的文件总大小（不含文件夹）。"""
        if not node_ids:
            return 0

        result = await db.execute(
            select(func.coalesce(func.sum(FileNode.size), 0)).where(
                FileNode.id.in_(node_ids),
                FileNode.is_folder.is_(False),
            )
        )
        return int(result.scalar_one() or 0)

    async def list_minio_keys_by_ids(self, db: AsyncSession, *, node_ids: list[int]) -> set[str]:
        """提取待删除节点涉及的 MinIO 对象键（排除空值）。"""
        if not node_ids:
            return set()

        result = await db.execute(
            select(FileNode.minio_obj_key)
            .where(
                FileNode.id.in_(node_ids),
                FileNode.minio_obj_key.is_not(None),
            )
            .distinct()
        )
        return {str(key) for key in result.scalars().all() if key}

    async def list_referenced_minio_keys_outside_ids(
        self,
        db: AsyncSession,
        *,
        minio_keys: set[str],
        excluded_node_ids: list[int],
    ) -> set[str]:
        """查询仍被“待删除集合外”节点引用的对象键，防止秒传场景误删物理文件。"""
        if not minio_keys:
            return set()

        stmt = select(FileNode.minio_obj_key).where(
            FileNode.minio_obj_key.in_(minio_keys),
            FileNode.minio_obj_key.is_not(None),
        )
        if excluded_node_ids:
            stmt = stmt.where(~FileNode.id.in_(excluded_node_ids))

        result = await db.execute(stmt.distinct())
        return {str(key) for key in result.scalars().all() if key}

    async def decrease_user_used_capacity_atomically(
        self,
        db: AsyncSession,
        *,
        user_id: int,
        size: int,
    ) -> None:
        """原子退还用户容量：used_capacity = used_capacity - size。"""
        if size <= 0:
            return

        await db.execute(
            update(User)
            .where(User.id == user_id)
            .values(used_capacity=User.used_capacity - size)
        )

    async def hard_delete_nodes(self, db: AsyncSession, *, node_ids: list[int]) -> int:
        """从数据库彻底删除节点记录（按“叶子 -> 父节点”顺序分批删除，规避自关联外键约束）。"""
        if not node_ids:
            return 0

        # MySQL 在自关联外键（parent_id -> id）下，直接 DELETE ... WHERE id IN (...)
        # 可能因执行顺序先删父节点而触发 1451 约束错误。
        # 这里改为循环删除“当前集合中的叶子节点”，确保始终先删子孙、后删父节点。
        remaining_ids = set(int(node_id) for node_id in node_ids)
        deleted_total = 0

        while remaining_ids:
            # 1) 先查出 remaining_ids 内“被当作父节点”的 ID 集合
            # 2) remaining_ids - parent_ids 即为本轮叶子节点集合
            parent_ids_result = await db.execute(
                select(FileNode.parent_id)
                .where(
                    FileNode.id.in_(remaining_ids),
                    FileNode.parent_id.is_not(None),
                    FileNode.parent_id.in_(remaining_ids),
                )
                .distinct()
            )
            parent_ids = {int(parent_id) for parent_id in parent_ids_result.scalars().all() if parent_id is not None}
            leaf_ids = sorted(remaining_ids - parent_ids)

            if not leaf_ids:
                raise ValueError(
                    f"hard_delete_nodes blocked by FK constraints, remaining_ids={sorted(remaining_ids)}"
                )

            # 仅按叶子 ID 删除，避免 MySQL 1093（目标表与子查询同表）限制。
            delete_result = await db.execute(
                delete(FileNode).where(FileNode.id.in_(leaf_ids))
            )
            deleted_in_round = int(delete_result.rowcount or 0)
            deleted_total += deleted_in_round

            existing_ids_result = await db.execute(
                select(FileNode.id).where(FileNode.id.in_(remaining_ids))
            )
            remaining_ids = {int(node_id) for node_id in existing_ids_result.scalars().all()}

            # 如果本轮一个都删不掉但仍有剩余，说明存在集合外子节点等约束阻塞，交由上层统一回滚并报错。
            if deleted_in_round == 0 and remaining_ids:
                raise ValueError(
                    f"hard_delete_nodes blocked by FK constraints, remaining_ids={sorted(remaining_ids)}"
                )

        return deleted_total

    async def bulk_soft_delete_nodes(
        self,
        db: AsyncSession,
        *,
        node_ids: list[int],
        deleted_at: datetime,
        delete_batch_id: str,
    ) -> int:
        """批量软删除节点，返回本次实际更新行数。"""
        if not node_ids:
            return 0

        update_stmt = (
            update(FileNode)
            .where(FileNode.id.in_(node_ids))
            .values(
                is_deleted=True,
                deleted_at=deleted_at,
                delete_batch_id=delete_batch_id,
            )
        )
        update_result = await db.execute(update_stmt)
        return int(update_result.rowcount or 0)

    async def restore_nodes_by_delete_batch_id(
        self,
        db: AsyncSession,
        *,
        user_id: int,
        delete_batch_id: str,
    ) -> int:
        """按删除批次号批量恢复节点。"""
        update_stmt = (
            update(FileNode)
            .where(
                FileNode.user_id == user_id,
                FileNode.delete_batch_id == delete_batch_id,
            )
            .values(
                is_deleted=False,
                deleted_at=None,
                delete_batch_id=None,
            )
        )
        update_result = await db.execute(update_stmt)
        return int(update_result.rowcount or 0)

    async def restore_node_by_id(
        self,
        db: AsyncSession,
        *,
        user_id: int,
        node_id: int,
    ) -> int:
        """按节点ID恢复单条记录（兼容无批次号老数据）。"""
        update_stmt = (
            update(FileNode)
            .where(
                FileNode.user_id == user_id,
                FileNode.id == node_id,
            )
            .values(
                is_deleted=False,
                deleted_at=None,
                delete_batch_id=None,
            )
        )
        update_result = await db.execute(update_stmt)
        return int(update_result.rowcount or 0)

    async def update_node_parent_id(
        self,
        db: AsyncSession,
        *,
        user_id: int,
        node_id: int,
        parent_id: int | None,
    ) -> None:
        """更新目标节点 parent_id（用于恢复时父目录降级到根目录）。"""
        await db.execute(
            update(FileNode)
            .where(
                FileNode.user_id == user_id,
                FileNode.id == node_id,
            )
            .values(parent_id=parent_id)
        )

    async def update_node_name(
        self,
        db: AsyncSession,
        *,
        user_id: int,
        node_id: int,
        name: str,
    ) -> None:
        """更新目标节点名称（用于恢复冲突时重命名）。"""
        await db.execute(
            update(FileNode)
            .where(
                FileNode.user_id == user_id,
                FileNode.id == node_id,
            )
            .values(name=name)
        )

    async def update_node_name_and_ext(
        self,
        db: AsyncSession,
        *,
        user_id: int,
        node_id: int,
        name: str,
        ext: str | None,
    ) -> None:
        """更新目标节点名称与扩展名。"""
        await db.execute(
            update(FileNode)
            .where(
                FileNode.user_id == user_id,
                FileNode.id == node_id,
            )
            .values(name=name, ext=ext)
        )

    async def get_minio_obj_key_by_hash(self, db: AsyncSession, *, file_hash: str) -> Optional[str]:
        """按文件哈希查询已存在对象键，用于秒传。"""
        result = await db.execute(
            select(FileNode.minio_obj_key).where(
                FileNode.file_hash == file_hash,
                FileNode.is_folder.is_(False),
                FileNode.minio_obj_key.is_not(None),
            )
        )
        return result.scalars().first()

    async def get_existing_physical_file_by_hash(
        self,
        db: AsyncSession,
        *,
        file_hash: str,
    ) -> Optional[FileNode]:
        """按文件哈希查询一条可复用的物理文件记录（用于秒传）。"""
        result = await db.execute(
            select(FileNode).where(
                FileNode.file_hash == file_hash,
                FileNode.is_folder.is_(False),
                FileNode.is_deleted.is_(False),
                FileNode.minio_obj_key.is_not(None),
            )
        )
        return result.scalars().first()

    async def get_upload_task_by_upload_id(
        self,
        db: AsyncSession,
        *,
        upload_id: str,
        user_id: str,
    ) -> Optional[UploadTask]:
        """查询当前用户的分片上传任务。"""
        result = await db.execute(
            select(UploadTask).where(
                UploadTask.upload_id == upload_id,
                UploadTask.user_id == user_id,
            )
        )
        return result.scalars().first()

    async def create_upload_task(self, db: AsyncSession, *, task_data: dict) -> UploadTask:
        """创建分片上传任务记录。"""
        task = UploadTask(**task_data)
        db.add(task)
        await db.flush()
        await db.refresh(task)
        return task

    async def create_file_node(self, db: AsyncSession, *, file_data: dict) -> FileNode:
        """创建文件或文件夹节点。"""
        file_node = FileNode(**file_data)
        db.add(file_node)
        await db.flush()
        await db.refresh(file_node)
        return file_node

    @staticmethod
    def _escape_like_keyword(keyword: str) -> str:
        return (
            keyword.replace("\\", "\\\\")
            .replace("%", "\\%")
            .replace("_", "\\_")
        )

    def _search_condition(self, *, user_id: int, keyword: str, include_folders: bool):
        pattern = f"%{self._escape_like_keyword(keyword.strip().lower())}%"
        conditions = [
            FileNode.user_id == user_id,
            FileNode.is_deleted.is_(False),
            func.lower(FileNode.name).like(pattern, escape="\\"),
        ]
        if not include_folders:
            conditions.append(FileNode.is_folder.is_(False))
        return conditions

    async def count_search_nodes(
        self,
        db: AsyncSession,
        *,
        user_id: int,
        keyword: str,
        include_folders: bool = True,
    ) -> int:
        """统计当前用户关键词搜索命中的文件/文件夹数量。"""
        result = await db.execute(
            select(func.count(FileNode.id)).where(
                *self._search_condition(
                    user_id=user_id,
                    keyword=keyword,
                    include_folders=include_folders,
                )
            )
        )
        return int(result.scalar_one() or 0)

    async def search_nodes(
        self,
        db: AsyncSession,
        *,
        user_id: int,
        keyword: str,
        include_folders: bool = True,
        sort_by: Literal["name", "created_at", "updated_at", "size"] = "updated_at",
        order: Literal["asc", "desc"] = "desc",
        skip: int = 0,
        limit: int | None = None,
    ) -> list[FileNode]:
        """按名称搜索当前用户未删除的文件/文件夹。"""
        sort_columns = {
            "name": FileNode.name,
            "created_at": FileNode.created_at,
            "updated_at": FileNode.updated_at,
            "size": FileNode.size,
        }
        sort_column = sort_columns[sort_by]
        sort_clause = sort_column.asc() if order == "asc" else sort_column.desc()

        stmt = (
            select(FileNode)
            .where(
                *self._search_condition(
                    user_id=user_id,
                    keyword=keyword,
                    include_folders=include_folders,
                )
            )
            .order_by(FileNode.is_folder.desc(), sort_clause, FileNode.id.asc())
        )
        if skip > 0:
            stmt = stmt.offset(skip)
        if limit is not None:
            stmt = stmt.limit(limit)

        result = await db.execute(stmt)
        return list(result.scalars().all())

    async def list_children(
        self,
        db: AsyncSession,
        *,
        user_id: int,
        parent_id: int | None,
        sort_by: Literal["name", "created_at", "updated_at", "size"] = "created_at",
        order: Literal["asc", "desc"] = "desc",
        skip: int = 0,
        limit: int | None = None,
    ) -> list[FileNode]:
        """查询用户指定目录下的直接子节点。"""
        stmt = select(FileNode).where(
            FileNode.user_id == user_id,
            FileNode.is_deleted.is_(False),
        )
        if parent_id is None:
            stmt = stmt.where(FileNode.parent_id.is_(None))
        else:
            stmt = stmt.where(FileNode.parent_id == parent_id)

        sort_columns = {
            "name": FileNode.name,
            "created_at": FileNode.created_at,
            "updated_at": FileNode.updated_at,
            "size": FileNode.size,
        }
        sort_column = sort_columns[sort_by]
        sort_clause = sort_column.asc() if order == "asc" else sort_column.desc()

        stmt = stmt.order_by(FileNode.is_folder.desc(), sort_clause, FileNode.id.asc())
        if skip > 0:
            stmt = stmt.offset(skip)
        if limit is not None:
            stmt = stmt.limit(limit)
        result = await db.execute(stmt)
        return list(result.scalars().all())

    async def count_children(
        self,
        db: AsyncSession,
        *,
        user_id: int,
        parent_id: int | None,
    ) -> int:
        stmt = select(func.count(FileNode.id)).where(
            FileNode.user_id == user_id,
            FileNode.is_deleted.is_(False),
        )
        if parent_id is None:
            stmt = stmt.where(FileNode.parent_id.is_(None))
        else:
            stmt = stmt.where(FileNode.parent_id == parent_id)

        result = await db.execute(stmt)
        return int(result.scalar_one() or 0)

    async def list_favorites(
        self,
        db: AsyncSession,
        *,
        user_id: int,
        sort_by: Literal["name", "created_at", "updated_at", "size"] = "created_at",
        order: Literal["asc", "desc"] = "desc",
        skip: int = 0,
        limit: int | None = None,
    ) -> list[FileNode]:
        """分页查询当前用户收藏的文件/文件夹。"""
        sort_columns = {
            "name": FileNode.name,
            "created_at": FileNode.created_at,
            "updated_at": FileNode.updated_at,
            "size": FileNode.size,
        }
        sort_column = sort_columns[sort_by]
        sort_clause = sort_column.asc() if order == "asc" else sort_column.desc()

        stmt = (
            select(FileNode)
            .where(
                FileNode.user_id == user_id,
                FileNode.is_deleted.is_(False),
                FileNode.is_starred.is_(True),
            )
            .order_by(FileNode.is_folder.desc(), sort_clause, FileNode.id.asc())
        )
        if skip > 0:
            stmt = stmt.offset(skip)
        if limit is not None:
            stmt = stmt.limit(limit)

        result = await db.execute(stmt)
        return list(result.scalars().all())

    async def set_favorite_status(
        self,
        db: AsyncSession,
        *,
        user_id: int,
        file_id: int,
        is_starred: bool,
    ) -> int:
        """设置当前用户单个文件/文件夹的收藏状态。"""
        update_result = await db.execute(
            update(FileNode)
            .where(
                FileNode.id == file_id,
                FileNode.user_id == user_id,
                FileNode.is_deleted.is_(False),
            )
            .values(is_starred=is_starred)
        )
        return int(update_result.rowcount or 0)

    async def batch_set_favorite_status(
        self,
        db: AsyncSession,
        *,
        user_id: int,
        file_ids: list[int],
        is_starred: bool,
    ) -> int:
        """批量设置当前用户文件/文件夹的收藏状态。"""
        if not file_ids:
            return 0

        update_result = await db.execute(
            update(FileNode)
            .where(
                FileNode.id.in_(file_ids),
                FileNode.user_id == user_id,
                FileNode.is_deleted.is_(False),
            )
            .values(is_starred=is_starred)
        )
        return int(update_result.rowcount or 0)

    async def folder_name_exists_in_parent(
        self,
        db: AsyncSession,
        *,
        user_id: int,
        parent_id: int | None,
        folder_name: str,
    ) -> bool:
        """检查同目录下是否已存在同名且未删除的文件夹。"""
        stmt = select(FileNode.id).where(
            FileNode.user_id == user_id,
            FileNode.is_deleted.is_(False),
            FileNode.is_folder.is_(True),
            FileNode.name == folder_name,
        )
        if parent_id is None:
            stmt = stmt.where(FileNode.parent_id.is_(None))
        else:
            stmt = stmt.where(FileNode.parent_id == parent_id)

        result = await db.execute(stmt.limit(1))
        return result.scalar_one_or_none() is not None

    async def node_name_exists_in_parent(
        self,
        db: AsyncSession,
        *,
        user_id: int,
        parent_id: int | None,
        node_name: str,
        exclude_node_id: int | None = None,
    ) -> bool:
        """检查同目录下是否存在同名且未删除的节点（文件或文件夹）。"""
        stmt = select(FileNode.id).where(
            FileNode.user_id == user_id,
            FileNode.is_deleted.is_(False),
            FileNode.name == node_name,
        )
        if parent_id is None:
            stmt = stmt.where(FileNode.parent_id.is_(None))
        else:
            stmt = stmt.where(FileNode.parent_id == parent_id)

        if exclude_node_id is not None:
            stmt = stmt.where(FileNode.id != exclude_node_id)

        result = await db.execute(stmt.limit(1))
        return result.scalar_one_or_none() is not None

    async def list_user_files_by_category(
        self,
        db: AsyncSession,
        *,
        user_id: int,
        known_exts: set[str],
        ext: str | None,
    ) -> list[FileNode]:
        """按分类扩展名查询当前用户文件（不含文件夹/已删除）。"""
        stmt = select(FileNode).where(
            FileNode.user_id == user_id,
            FileNode.is_folder.is_(False),
            FileNode.is_deleted.is_(False),
        )

        # 统一使用 lower(ext) 做匹配，兼容历史数据可能存在的大小写差异。
        ext_expr = func.lower(FileNode.ext)
        normalized_known_exts = sorted({str(item).strip().lower() for item in known_exts if str(item).strip()})

        if ext is None:
            stmt = stmt.where(ext_expr.in_(normalized_known_exts))
        elif ext == "other":
            stmt = stmt.where(
                FileNode.ext.is_not(None),
                FileNode.ext != "",
                ~ext_expr.in_(normalized_known_exts),
            )
        else:
            stmt = stmt.where(ext_expr == ext)

        stmt = stmt.order_by(FileNode.updated_at.desc(), FileNode.id.asc())
        result = await db.execute(stmt)
        return list(result.scalars().all())


    async def increase_user_used_capacity_atomically(
        self,
        db: AsyncSession,
        *,
        user_id: int,
        size: int,
    ) -> bool:
        """原子增加用户已用容量，超限时返回 False。"""
        update_stmt = (
            update(User)
            .where(
                User.id == user_id,
                User.used_capacity + size <= User.total_capacity,
            )
            .values(used_capacity=User.used_capacity + size)
        )
        update_result = await db.execute(update_stmt)
        return update_result.rowcount == 1


file_repository = FileRepository()
