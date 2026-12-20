"""分享业务服务。"""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import secrets
import string
from typing import Literal

from jose import JWTError, jwt
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import get_settings
from core.security import ALGORITHM, create_access_token
from exceptions import (
    FileTransactionFailedError,
    ShareAccessDeniedError,
    ShareExtractCodeInvalidError,
    ShareNotFoundError,
    ShareOperationDeniedError,
    ShareSourceFileInvalidError,
    ShareTargetFileNotFoundError,
    ShareTargetFolderNotFoundError,
    ShareTokenInvalidError,
    ShareUnavailableError,
    StorageCapacityExceededError,
)
from models.file_nodes import FileNode
from models.share_links import ShareLink
from models.user import User
from repositories.file_repository import file_repository
from repositories.share_repository import share_repository
from repositories.user_repository import user_repository
from schemas.share import (
    ShareBatchCancelData,
    ShareBatchCancelFailedItem,
    ShareCancelData,
    ShareCredentialsData,
    ShareCreateData,
    ShareListData,
    ShareListItemData,
    ShareRootFileInfo,
    ShareSharerInfo,
    SharedFileListItem,
    ShareVerifyData,
)
from services.core_file_service import CoreFileService

settings = get_settings()


@dataclass(slots=True)
class ShareTokenPayload:
    """解析后的分享令牌载荷。"""

    share_id: int
    root_file_id: int
    receiver_user_id: int | None = None


class ShareService:
    """分享创建、校验、浏览与转存服务。"""

    def __init__(self) -> None:
        self.file_repository = file_repository
        self.share_repository = share_repository
        self.core_file_service = CoreFileService(repository=file_repository)

    @staticmethod
    def _is_share_expired(expire_at: datetime | None) -> bool:
        if expire_at is None:
            return False

        if expire_at.tzinfo is None:
            expire_at = expire_at.replace(tzinfo=timezone.utc)
        return datetime.now(timezone.utc) > expire_at

    @staticmethod
    def _generate_extract_code() -> str:
        charset = string.ascii_lowercase + string.digits
        return "".join(secrets.choice(charset) for _ in range(4))

    @classmethod
    def _get_share_status(cls, *, is_cancelled: bool, expire_at: datetime | None) -> str:
        if is_cancelled:
            return "cancelled"
        if cls._is_share_expired(expire_at):
            return "expired"
        return "active"

    @staticmethod
    def _fmt_datetime(dt: datetime | None) -> str | None:
        if dt is None:
            return None
        return dt.replace(microsecond=0).isoformat()

    @staticmethod
    def _build_clipboard_text(share_key: str, extract_code: str | None) -> str:
        if extract_code:
            return (
                "【AeroDrive】发来分享，复制本段文本打开客户端即可获取。"
                f"口令：{share_key}，提取码：{extract_code}"
            )
        return (
            "【AeroDrive】发来分享，复制本段文本打开客户端即可获取。"
            f"口令：{share_key}"
        )

    def _decode_share_token(self, token: str) -> ShareTokenPayload:
        try:
            payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[ALGORITHM])
            token_type = str(payload.get("token_type") or "")
            if token_type != "share":
                raise ShareTokenInvalidError()

            share_id = int(payload.get("share_id"))
            root_file_id = int(payload.get("root_file_id"))
            receiver_user_id_raw = payload.get("receiver_user_id")
            receiver_user_id = int(receiver_user_id_raw) if receiver_user_id_raw is not None else None
            return ShareTokenPayload(
                share_id=share_id,
                root_file_id=root_file_id,
                receiver_user_id=receiver_user_id,
            )
        except (JWTError, ValueError, TypeError) as exc:
            raise ShareTokenInvalidError() from exc

    async def _get_active_share_and_root(
        self,
        *,
        db: AsyncSession,
        share_id: int,
    ) -> tuple[ShareLink, FileNode]:
        share = await self.share_repository.get_share_by_id(db, share_id=share_id)
        if share is None:
            raise ShareUnavailableError()

        if share.is_cancelled or self._is_share_expired(share.expire_at):
            raise ShareUnavailableError()

        root_file = await self.file_repository.get_user_file_node_by_id(
            db,
            file_id=int(share.file_id),
            user_id=int(share.user_id),
        )
        if root_file is None:
            raise ShareUnavailableError()

        return share, root_file

    @staticmethod
    def _is_descendant_of_selected_root(
        node_id: int,
        *,
        parent_map: dict[int, int | None],
        selected_root_ids: set[int],
    ) -> bool:
        current_parent_id = parent_map.get(node_id)
        while current_parent_id is not None:
            if current_parent_id in selected_root_ids:
                return True
            current_parent_id = parent_map.get(current_parent_id)
        return False

    @staticmethod
    def _collect_subtree_rows(
        root_id: int,
        *,
        node_map: dict[int, dict[str, object]],
        children_map: dict[int, list[int]],
    ) -> list[dict[str, object]]:
        ordered_rows: list[dict[str, object]] = []
        stack = [root_id]

        while stack:
            current_id = stack.pop()
            row = node_map.get(current_id)
            if row is None:
                continue

            ordered_rows.append(row)
            for child_id in reversed(children_map.get(current_id, [])):
                stack.append(child_id)

        return ordered_rows

    async def create_share(
        self,
        *,
        db: AsyncSession,
        current_user: User,
        file_id: int,
        expire_days: int,
        need_extract_code: bool,
    ) -> ShareCreateData:
        target_node = await self.file_repository.get_user_file_node_by_id(
            db,
            file_id=file_id,
            user_id=current_user.id,
        )
        if target_node is None:
            raise ShareTargetFileNotFoundError()

        extract_code = self._generate_extract_code() if need_extract_code else None
        expire_at = None
        if expire_days > 0:
            expire_at = datetime.now(timezone.utc) + timedelta(days=expire_days)

        share_key: str | None = None
        for _ in range(30):
            share_key = secrets.token_hex(3)
            try:
                await self.share_repository.create_share_link(
                    db,
                    share_data={
                        "share_key": share_key,
                        "user_id": current_user.id,
                        "file_id": target_node.id,
                        "extract_code": extract_code,
                        "expire_at": expire_at,
                        "is_cancelled": False,
                    },
                )
                break
            except IntegrityError:
                await db.rollback()
        else:
            raise FileTransactionFailedError()

        return ShareCreateData(
            share_key=share_key,
            extract_code=extract_code,
            expire_at=expire_at,
            clipboard_text=self._build_clipboard_text(share_key, extract_code),
        )

    async def list_my_shares(
        self,
        *,
        db: AsyncSession,
        current_user: User,
        page: int,
        page_size: int,
        sort_by: Literal["name", "view_count", "save_count", "created_at"] = "created_at",
        order: Literal["asc", "desc"] = "desc",
    ) -> ShareListData:
        total = await self.share_repository.count_user_shares(db, user_id=int(current_user.id))
        skip = (page - 1) * page_size
        rows = await self.share_repository.list_user_shares(
            db,
            user_id=int(current_user.id),
            skip=skip,
            limit=page_size,
            sort_by=sort_by,
            order=order,
        )

        return ShareListData(
            shares=[
                ShareListItemData(
                    id=int(row["id"]),
                    share_key=str(row["share_key"]),
                    file_id=int(row["file_id"]),
                    name=str(row["name"]),
                    is_folder=bool(row["is_folder"]),
                    view_count=int(row["view_count"] or 0),
                    save_count=int(row["save_count"] or 0),
                    created_at=self._fmt_datetime(row["created_at"]) or "",
                    expire_at=self._fmt_datetime(row["expire_at"]),
                    is_cancelled=bool(row["is_cancelled"]),
                    status=self._get_share_status(
                        is_cancelled=bool(row["is_cancelled"]),
                        expire_at=row["expire_at"],
                    ),
                )
                for row in rows
            ],
            has_more=page * page_size < total,
            total=total,
        )

    async def get_my_share_credentials(
        self,
        *,
        db: AsyncSession,
        current_user: User,
        share_id: int,
    ) -> ShareCredentialsData:
        share = await self.share_repository.get_share_by_id(db, share_id=share_id)
        if share is None or int(share.user_id) != int(current_user.id):
            raise ShareAccessDeniedError()
        if share.is_cancelled or self._is_share_expired(share.expire_at):
            raise ShareUnavailableError()

        return ShareCredentialsData(
            id=int(share.id),
            share_key=str(share.share_key),
            extract_code=share.extract_code,
        )

    async def cancel_share(
        self,
        *,
        db: AsyncSession,
        current_user: User,
        share_id: int,
    ) -> ShareCancelData:
        share = await self.share_repository.get_share_by_id(db, share_id=share_id)
        if share is None:
            raise ShareNotFoundError()
        if int(share.user_id) != int(current_user.id):
            raise ShareOperationDeniedError()

        if not bool(share.is_cancelled):
            await self.share_repository.mark_shares_cancelled(
                db,
                share_ids=[share_id],
                user_id=int(current_user.id),
            )

        return ShareCancelData(id=share_id, status="cancelled")

    async def batch_cancel_shares(
        self,
        *,
        db: AsyncSession,
        current_user: User,
        share_ids: list[int],
    ) -> ShareBatchCancelData:
        shares = await self.share_repository.list_shares_by_ids(db, share_ids=share_ids)
        share_map = {int(share.id): share for share in shares}

        cancelled_ids: list[int] = []
        failed: list[ShareBatchCancelFailedItem] = []
        for share_id in share_ids:
            share = share_map.get(share_id)
            if share is None:
                failed.append(ShareBatchCancelFailedItem(id=share_id, reason="分享不存在"))
                continue
            if int(share.user_id) != int(current_user.id):
                failed.append(ShareBatchCancelFailedItem(id=share_id, reason="无权操作该分享"))
                continue
            cancelled_ids.append(share_id)

        if cancelled_ids:
            await self.share_repository.mark_shares_cancelled(
                db,
                share_ids=cancelled_ids,
                user_id=int(current_user.id),
            )

        return ShareBatchCancelData(
            cancelled_count=len(cancelled_ids),
            cancelled_ids=cancelled_ids,
            failed=failed or None,
        )

    async def verify_share_and_issue_token(
        self,
        *,
        db: AsyncSession,
        current_user: User,
        share_key: str,
        extract_code: str | None,
    ) -> ShareVerifyData:
        share = await self.share_repository.get_share_by_key(db, share_key=share_key)
        if share is None:
            raise ShareUnavailableError()

        if share.is_cancelled or self._is_share_expired(share.expire_at):
            raise ShareUnavailableError()

        root_file = await self.file_repository.get_user_file_node_by_id(
            db,
            file_id=int(share.file_id),
            user_id=int(share.user_id),
        )
        if root_file is None:
            raise ShareUnavailableError()

        if share.extract_code:
            incoming_code = (extract_code or "").strip().lower()
            if incoming_code != str(share.extract_code).strip().lower():
                raise ShareExtractCodeInvalidError()

        share_token = create_access_token(
            data={
                "token_type": "share",
                "share_id": int(share.id),
                "root_file_id": int(share.file_id),
                "receiver_user_id": int(current_user.id),
            },
            expires_delta=timedelta(hours=2),
        )

        sharer = await user_repository.get(db, int(share.user_id))
        sharer_name = "未知用户"
        if sharer is not None:
            sharer_name = str(sharer.username or sharer.email or "未知用户")

        return ShareVerifyData(
            share_token=share_token,
            sharer_info=ShareSharerInfo(nickname=sharer_name, avatar=sharer.avatar, id=sharer.id),
            root_file=ShareRootFileInfo(
                file_id=int(root_file.id),
                name=str(root_file.name),
                is_folder=bool(root_file.is_folder),
            ),
        )

    async def list_shared_files(
        self,
        *,
        db: AsyncSession,
        share_token: str,
        parent_id: int | None,
    ) -> list[SharedFileListItem]:
        token_payload = self._decode_share_token(share_token)
        share, root_file = await self._get_active_share_and_root(
            db=db,
            share_id=token_payload.share_id,
        )

        if int(root_file.id) != token_payload.root_file_id:
            raise ShareTokenInvalidError()

        if parent_id is None:
            return [
                SharedFileListItem(
                    file_id=int(root_file.id),
                    name=str(root_file.name),
                    is_folder=bool(root_file.is_folder),
                    size=int(root_file.size or 0),
                )
            ]
        else:
            is_in_scope = await self.file_repository.is_node_in_subtree_by_cte(
                db,
                root_id=int(root_file.id),
                node_id=parent_id,
                user_id=int(share.user_id),
            )
            if not is_in_scope:
                raise ShareAccessDeniedError()

            parent_node = await self.file_repository.get_user_file_node_by_id(
                db,
                file_id=parent_id,
                user_id=int(share.user_id),
            )
            if parent_node is None:
                raise ShareAccessDeniedError()

            if not bool(parent_node.is_folder):
                return []

            children = await self.file_repository.list_children(
                db,
                user_id=int(share.user_id),
                parent_id=parent_id,
            )

        return [
            SharedFileListItem(
                file_id=int(node.id),
                name=str(node.name),
                is_folder=bool(node.is_folder),
                size=int(node.size or 0),
            )
            for node in children
        ]

    async def save_to_my_drive(
        self,
        *,
        db: AsyncSession,
        current_user: User,
        share_token: str,
        source_file_ids: list[int],
        target_parent_id: int,
    ) -> int:
        token_payload = self._decode_share_token(share_token)
        share, root_file = await self._get_active_share_and_root(
            db=db,
            share_id=token_payload.share_id,
        )
        if int(root_file.id) != token_payload.root_file_id:
            raise ShareTokenInvalidError()

        if (
            token_payload.receiver_user_id is not None
            and token_payload.receiver_user_id != int(current_user.id)
        ):
            raise ShareTokenInvalidError()

        resolved_target_parent_id: int | None = None if target_parent_id == 0 else target_parent_id
        if resolved_target_parent_id is not None:
            parent = await self.file_repository.get_valid_parent_folder(
                db,
                parent_id=resolved_target_parent_id,
                user_id=current_user.id,
            )
            if parent is None:
                raise ShareTargetFolderNotFoundError()

        shared_tree_rows = await self.file_repository.list_subtree_nodes_by_cte(
            db,
            root_id=int(root_file.id),
            user_id=int(share.user_id),
        )
        if not shared_tree_rows:
            raise ShareUnavailableError()

        node_map = {int(row["id"]): row for row in shared_tree_rows}
        parent_map = {
            int(row["id"]): int(row["parent_id"]) if row["parent_id"] is not None else None
            for row in shared_tree_rows
        }
        depth_map = {int(row["id"]): int(row["depth"] or 0) for row in shared_tree_rows}

        children_map: dict[int, list[int]] = {}
        for row in shared_tree_rows:
            parent_id = row["parent_id"]
            if parent_id is None:
                continue
            children_map.setdefault(int(parent_id), []).append(int(row["id"]))
        for child_ids in children_map.values():
            child_ids.sort()

        unique_source_ids = sorted(
            {int(item) for item in source_file_ids},
            key=lambda item: (depth_map.get(item, 10**9), item),
        )
        for source_id in unique_source_ids:
            if source_id not in node_map:
                raise ShareSourceFileInvalidError()

        normalized_root_ids: list[int] = []
        normalized_root_id_set: set[int] = set()
        for candidate_id in unique_source_ids:
            if self._is_descendant_of_selected_root(
                candidate_id,
                parent_map=parent_map,
                selected_root_ids=normalized_root_id_set,
            ):
                continue
            normalized_root_ids.append(candidate_id)
            normalized_root_id_set.add(candidate_id)

        subtree_cache: dict[int, list[dict[str, object]]] = {}
        total_copy_size = 0
        for root_id in normalized_root_ids:
            rows = self._collect_subtree_rows(
                root_id,
                node_map=node_map,
                children_map=children_map,
            )
            if not rows:
                raise ShareSourceFileInvalidError()
            subtree_cache[root_id] = rows
            total_copy_size += sum(int(row["size"] or 0) for row in rows if not bool(row["is_folder"]))

        if total_copy_size > 0:
            updated = await self.file_repository.increase_user_used_capacity_atomically(
                db,
                user_id=current_user.id,
                size=total_copy_size,
            )
            if not updated:
                raise StorageCapacityExceededError()

        try:
            copied_count = 0
            for root_id in normalized_root_ids:
                rows = subtree_cache[root_id]
                old_to_new_id: dict[int, int] = {}

                for row in rows:
                    old_id = int(row["id"])
                    old_parent_id = row["parent_id"]

                    if old_id == root_id:
                        new_parent_id = resolved_target_parent_id
                        final_name = await self.core_file_service.resolve_node_name_conflict(
                            db=db,
                            user_id=current_user.id,
                            parent_id=new_parent_id,
                            node_name=str(row["name"]),
                            is_folder=bool(row["is_folder"]),
                            exclude_node_id=None,
                        )
                    else:
                        parent_new_id = old_to_new_id.get(int(old_parent_id)) if old_parent_id is not None else None
                        if parent_new_id is None:
                            raise FileTransactionFailedError()
                        new_parent_id = parent_new_id
                        final_name = str(row["name"])

                    new_node = await self.file_repository.create_file_node(
                        db,
                        file_data={
                            "user_id": current_user.id,
                            "parent_id": new_parent_id,
                            "name": final_name,
                            "is_folder": bool(row["is_folder"]),
                            "ext": row["ext"],
                            "size": int(row["size"] or 0),
                            "file_hash": row["file_hash"],
                            "minio_obj_key": row["minio_obj_key"],
                        },
                    )
                    old_to_new_id[old_id] = int(new_node.id)
                    copied_count += 1

            await self.share_repository.increase_save_count(
                db,
                share_id=int(share.id),
                step=1,
            )
            await db.commit()
        except Exception as exc:
            await db.rollback()
            raise FileTransactionFailedError() from exc

        return copied_count


share_service = ShareService()
