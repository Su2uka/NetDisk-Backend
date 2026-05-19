"""回收站与生命周期管理服务。"""

from datetime import datetime, timedelta, timezone
import logging
import uuid

from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from core.config import get_settings
from core.minio_client import minio_client
from exceptions import (
    FileNotFoundOrDeniedError,
    FileNotInTrashError,
    FileTransactionFailedError,
)
from models.user import User
from repositories.file_repository import FileRepository, file_repository
from schemas.file import (
    PermanentDeleteData,
    RestoreData,
    TrashClearData,
    TrashCleanupStatsData,
    TrashListData,
    TrashListItemData,
    TrashMoveData,
    TrashRestoreAllData,
)
from services.core_file_service import CoreFileService

settings = get_settings()
logger = logging.getLogger(__name__)


class TrashService:
    """回收站、恢复与硬删除服务。"""

    def __init__(
        self,
        repository: FileRepository = file_repository,
        core_file_service: CoreFileService | None = None,
    ):
        self.repository = repository
        self.core_file_service = core_file_service or CoreFileService(repository=repository)

    async def _delete_trashed_subtree(
        self,
        *,
        db: AsyncSession,
        user_id: int,
        file_id: int,
    ) -> tuple[int, int, int, list[str]]:
        """删除回收站中的一个根节点及其子树，返回删除统计。"""
        ids_to_delete = await self.repository.list_deleted_subtree_ids_by_cte(
            db,
            file_id=file_id,
            user_id=user_id,
        )
        if not ids_to_delete:
            raise FileNotFoundOrDeniedError()

        total_freed_size = await self.repository.sum_file_size_by_ids(
            db,
            node_ids=ids_to_delete,
        )
        all_minio_keys = await self.repository.list_minio_keys_by_ids(
            db,
            node_ids=ids_to_delete,
        )
        referenced_by_others = await self.repository.list_referenced_minio_keys_outside_ids(
            db,
            minio_keys=all_minio_keys,
            excluded_node_ids=ids_to_delete,
        )
        safe_to_delete_minio_keys = sorted(all_minio_keys - referenced_by_others)

        await self.repository.decrease_user_used_capacity_atomically(
            db,
            user_id=user_id,
            size=total_freed_size,
        )
        deleted_count = await self.repository.hard_delete_nodes(
            db,
            node_ids=ids_to_delete,
        )

        return deleted_count, total_freed_size, len(safe_to_delete_minio_keys), safe_to_delete_minio_keys

    @staticmethod
    def _remove_minio_objects(minio_keys: list[str]) -> None:
        """批量删除 MinIO 物理对象，并消费错误迭代器。"""
        if not minio_keys:
            return

        from minio.deleteobjects import DeleteObject

        delete_errors = minio_client.remove_objects(
            settings.MINIO_BUCKET,
            [DeleteObject(obj_key) for obj_key in minio_keys],
        )
        for err in delete_errors:
            logger.error("MinIO remove_objects partial error: %s", err)

    async def list_trash_files(
        self,
        *,
        db: AsyncSession,
        current_user: User,
        skip: int = 0,
        limit: int = 50,
    ) -> TrashListData:
        """获取回收站文件列表，仅返回显式删除的顶层节点。"""
        nodes = await self.repository.list_trash_top_level_nodes(
            db,
            user_id=current_user.id,
            skip=skip,
            limit=limit,
        )

        def _fmt(dt: datetime | None) -> str:
            return dt.strftime("%Y-%m-%d %H:%M:%S") if dt is not None else ""

        return TrashListData(
            files=[
                TrashListItemData(
                    id=node.id,
                    name=node.name,
                    parent_id=node.parent_id,
                    is_folder=node.is_folder,
                    size=int(node.size or 0),
                    deleted_at=_fmt(node.deleted_at),
                    delete_batch_id=node.delete_batch_id,
                )
                for node in nodes
            ]
        )

    async def move_to_trash(
        self,
        *,
        db: AsyncSession,
        current_user: User,
        file_id: int,
    ) -> TrashMoveData:
        """将文件/文件夹移入回收站（软删除，支持递归）。"""
        target_node = await self.repository.get_user_node_by_id(
            db,
            file_id=file_id,
            user_id=current_user.id,
        )
        if target_node is None:
            raise FileNotFoundOrDeniedError()

        if target_node.is_deleted:
            return TrashMoveData(
                file_id=target_node.id,
                affected_count=0,
                delete_batch_id=target_node.delete_batch_id,
                already_in_trash=True,
            )

        batch_id = uuid.uuid4().hex
        now_time = datetime.now(timezone.utc)
        alive_node_ids = await self.repository.list_alive_subtree_ids_by_cte(
            db,
            file_id=file_id,
            user_id=current_user.id,
        )

        affected_count = 0
        if alive_node_ids:
            affected_count = await self.repository.bulk_soft_delete_nodes(
                db,
                node_ids=alive_node_ids,
                deleted_at=now_time,
                delete_batch_id=batch_id,
            )
            await db.commit()

        return TrashMoveData(
            file_id=target_node.id,
            affected_count=affected_count,
            delete_batch_id=batch_id if affected_count > 0 else None,
            already_in_trash=False,
        )

    async def restore_from_trash(
        self,
        *,
        db: AsyncSession,
        current_user: User,
        file_id: int,
    ) -> RestoreData:
        """从回收站恢复文件/文件夹，冲突时自动重命名。"""
        target_node = await self.repository.get_user_node_by_id(
            db,
            file_id=file_id,
            user_id=current_user.id,
        )
        if target_node is None:
            raise FileNotFoundOrDeniedError()

        if not target_node.is_deleted:
            return RestoreData(
                file_id=file_id,
                affected_count=0,
                already_restored=True,
                restored_to_root=False,
                was_renamed=False,
                new_name=target_node.name,
            )

        original_parent_id = target_node.parent_id
        restored_parent_id = original_parent_id
        if original_parent_id is not None:
            parent_node = await self.repository.get_user_node_by_id(
                db,
                file_id=original_parent_id,
                user_id=current_user.id,
            )
            if parent_node is None or parent_node.is_deleted:
                restored_parent_id = None

        final_name = await self.core_file_service.resolve_node_name_conflict(
            db=db,
            user_id=current_user.id,
            parent_id=restored_parent_id,
            node_name=target_node.name,
            is_folder=bool(target_node.is_folder),
            exclude_node_id=target_node.id,
        )
        was_renamed = final_name != target_node.name

        batch_id = target_node.delete_batch_id
        if batch_id:
            affected_count = await self.repository.restore_nodes_by_delete_batch_id(
                db,
                user_id=current_user.id,
                delete_batch_id=batch_id,
            )
        else:
            affected_count = await self.repository.restore_node_by_id(
                db,
                user_id=current_user.id,
                node_id=target_node.id,
            )

        try:
            await self.repository.update_node_parent_id(
                db,
                user_id=current_user.id,
                node_id=target_node.id,
                parent_id=restored_parent_id,
            )
            if was_renamed:
                await self.repository.update_node_name(
                    db,
                    user_id=current_user.id,
                    node_id=target_node.id,
                    name=final_name,
                )
            await db.commit()
        except Exception as exc:
            await db.rollback()
            raise FileTransactionFailedError() from exc

        return RestoreData(
            file_id=file_id,
            affected_count=affected_count,
            already_restored=False,
            restored_to_root=(original_parent_id is not None and restored_parent_id is None),
            was_renamed=was_renamed,
            new_name=final_name,
        )

    async def permanent_delete(
        self,
        *,
        db: AsyncSession,
        current_user: User,
        file_id: int,
    ) -> PermanentDeleteData:
        """彻底删除回收站节点并退还容量。"""
        target_node = await self.repository.get_user_node_by_id(
            db,
            file_id=file_id,
            user_id=current_user.id,
        )
        if target_node is None:
            raise FileNotFoundOrDeniedError()
        if not target_node.is_deleted:
            raise FileNotInTrashError()

        try:
            deleted_count, total_freed_size, minio_deleted_key_count, safe_to_delete_minio_keys = await self._delete_trashed_subtree(
                db=db,
                user_id=current_user.id,
                file_id=file_id,
            )
            await db.commit()
        except Exception as exc:
            await db.rollback()
            raise FileTransactionFailedError() from exc

        if safe_to_delete_minio_keys:
            try:
                await run_in_threadpool(self._remove_minio_objects, safe_to_delete_minio_keys)
            except Exception as exc:
                logger.error("MinIO physical delete failed after DB commit: %s", exc, exc_info=True)

        return PermanentDeleteData(
            file_id=file_id,
            deleted_count=deleted_count,
            freed_size=total_freed_size,
            minio_deleted_key_count=minio_deleted_key_count,
        )

    async def cleanup_expired_trash(
        self,
        *,
        db: AsyncSession,
        retention_days: int,
        batch_size: int = 100,
    ) -> TrashCleanupStatsData:
        """清理超过保留期的回收站节点。"""
        if retention_days < 0:
            retention_days = 0

        cutoff = datetime.now(timezone.utc) - timedelta(days=retention_days)
        cleaned_top_level_count = 0
        deleted_node_count = 0
        deleted_file_bytes = 0
        minio_deleted_key_count = 0

        while True:
            expired_nodes = await self.repository.list_expired_trash_top_level_nodes(
                db,
                cutoff=cutoff,
                limit=batch_size,
            )
            if not expired_nodes:
                break

            for node in expired_nodes:
                try:
                    (
                        deleted_count,
                        freed_size,
                        deleted_key_count,
                        safe_to_delete_minio_keys,
                    ) = await self._delete_trashed_subtree(
                        db=db,
                        user_id=int(node.user_id),
                        file_id=int(node.id),
                    )
                    await db.commit()
                except Exception as exc:
                    await db.rollback()
                    logger.error(
                        "Auto trash cleanup failed for node_id=%s user_id=%s",
                        node.id,
                        node.user_id,
                        exc_info=True,
                    )
                    continue

                cleaned_top_level_count += 1
                deleted_node_count += deleted_count
                deleted_file_bytes += freed_size
                minio_deleted_key_count += deleted_key_count

                if safe_to_delete_minio_keys:
                    try:
                        await run_in_threadpool(self._remove_minio_objects, safe_to_delete_minio_keys)
                    except Exception as exc:
                        logger.error(
                            "Auto trash cleanup MinIO delete failed for node_id=%s",
                            node.id,
                            exc_info=True,
                        )

        return TrashCleanupStatsData(
            cleaned_top_level_count=cleaned_top_level_count,
            deleted_node_count=deleted_node_count,
            deleted_file_bytes=deleted_file_bytes,
            minio_deleted_key_count=minio_deleted_key_count,
        )

    async def clear_trash(
        self,
        *,
        db: AsyncSession,
        current_user: User,
    ) -> TrashClearData:
        """一键清空回收站并退还容量。"""
        deleted_nodes = await self.repository.list_all_deleted_nodes_by_user(
            db,
            user_id=current_user.id,
        )
        ids_to_delete = [node.id for node in deleted_nodes]

        if not ids_to_delete:
            return TrashClearData(
                deleted_count=0,
                deleted_file_count=0,
                freed_size=0,
                minio_deleted_key_count=0,
            )

        deleted_file_count = sum(1 for node in deleted_nodes if not node.is_folder)
        total_freed_size = sum(
            int(node.size or 0)
            for node in deleted_nodes
            if not node.is_folder
        )

        all_minio_keys = {
            str(node.minio_obj_key).strip()
            for node in deleted_nodes
            if node.minio_obj_key and str(node.minio_obj_key).strip()
        }
        referenced_by_others = await self.repository.list_referenced_minio_keys_outside_ids(
            db,
            minio_keys=all_minio_keys,
            excluded_node_ids=ids_to_delete,
        )
        safe_to_delete_minio_keys = sorted(all_minio_keys - referenced_by_others)

        try:
            await self.repository.decrease_user_used_capacity_atomically(
                db,
                user_id=current_user.id,
                size=total_freed_size,
            )
            deleted_count = await self.repository.hard_delete_nodes(
                db,
                node_ids=ids_to_delete,
            )
            await db.commit()
        except Exception as exc:
            await db.rollback()
            logger.exception("FileTransactionFailedError", exc_info=True)
            raise FileTransactionFailedError() from exc

        if safe_to_delete_minio_keys:
            try:
                await run_in_threadpool(self._remove_minio_objects, safe_to_delete_minio_keys)
            except Exception as exc:
                logger.error("MinIO clear-trash physical delete failed: %s", exc, exc_info=True)

        return TrashClearData(
            deleted_count=deleted_count,
            deleted_file_count=deleted_file_count,
            freed_size=total_freed_size,
            minio_deleted_key_count=len(safe_to_delete_minio_keys),
        )

    async def restore_all_from_trash(
        self,
        *,
        db: AsyncSession,
        current_user: User,
    ) -> TrashRestoreAllData:
        """恢复回收站全部顶层节点，并返回聚合统计信息。"""
        top_level_nodes = await self.repository.list_trash_top_level_nodes(
            db,
            user_id=current_user.id,
            skip=0,
            limit=None,
        )
        top_level_count = len(top_level_nodes)
        if top_level_count == 0:
            return TrashRestoreAllData(
                total_restored_nodes=0,
                top_level_count=0,
                conflict_renamed_count=0,
                fallback_to_root_count=0,
            )

        total_restored_nodes = 0
        conflict_renamed_count = 0
        fallback_to_root_count = 0

        for node in top_level_nodes:
            restore_result = await self.restore_from_trash(
                db=db,
                current_user=current_user,
                file_id=int(node.id),
            )
            total_restored_nodes += int(restore_result.affected_count)
            if restore_result.was_renamed:
                conflict_renamed_count += 1
            if restore_result.restored_to_root:
                fallback_to_root_count += 1

        return TrashRestoreAllData(
            total_restored_nodes=total_restored_nodes,
            top_level_count=top_level_count,
            conflict_renamed_count=conflict_renamed_count,
            fallback_to_root_count=fallback_to_root_count,
        )
