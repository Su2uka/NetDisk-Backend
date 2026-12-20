"""分片上传引擎服务。"""

from pathlib import Path
import logging
import mimetypes
from uuid import uuid4

from botocore.exceptions import BotoCoreError, ClientError
from fastapi import status
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from core.config import get_settings
from core.s3_client import s3_client
from exceptions import (
    FileServiceError,
    FileTransactionFailedError,
    ParentFolderNotFoundError,
    PhysicalUploadFailedError,
    StorageCapacityExceededError,
)
from models.user import User
from repositories.file_repository import FileRepository, file_repository
from schemas.file import (
    MAX_MULTIPART_PARTS,
    MultipartAbortData,
    MultipartCompleteData,
    MultipartCompletePartRequest,
    MultipartCompletedPartData,
    MultipartInitData,
    MultipartPresignedPartData,
)
from services.core_file_service import CoreFileService

settings = get_settings()
logger = logging.getLogger(__name__)


class MultipartService:
    """MinIO/S3 分片上传管理服务。"""

    def __init__(
        self,
        repository: FileRepository = file_repository,
        core_file_service: CoreFileService | None = None,
    ):
        self.repository = repository
        self.core_file_service = core_file_service or CoreFileService(repository=repository)

    async def _list_completed_multipart_parts(
        self,
        *,
        object_key: str,
        upload_id: str,
    ) -> tuple[list[MultipartCompletedPartData], int]:
        """从对象存储分页读取已上传分片和实际总字节数。"""
        # S3 的 list_parts 是分页接口，分片很多时需要反复请求直到取完。
        # 这里返回的是对象存储的“真实状态”，用于断点续传时告诉前端哪些分片已经成功上传。
        completed_parts: list[MultipartCompletedPartData] = []
        part_marker = 0
        total_size = 0

        while True:
            # 通过 upload_id + object_key 查询当前 multipart 会话下已上传的分片。
            resp = await run_in_threadpool(
                s3_client.list_parts,
                Bucket=settings.MINIO_BUCKET,
                Key=object_key,
                UploadId=upload_id,
                PartNumberMarker=part_marker,
            )

            for part in resp.get("Parts", []):
                part_number = int(part.get("PartNumber", 0))
                size = int(part.get("Size", -1))
                if not 1 <= part_number <= MAX_MULTIPART_PARTS or size < 0:
                    raise FileServiceError(status.HTTP_502_BAD_GATEWAY, "对象存储返回了无效的分片信息")
                total_size += size
                completed_parts.append(
                    MultipartCompletedPartData(
                        part_number=part_number,
                        etag=str(part.get("ETag", "")),
                    )
                )

            if not bool(resp.get("IsTruncated")):
                break

            # 下一页从服务端返回的 marker 开始继续拉取。
            # 如果 marker 没有推进，说明响应异常，主动中断避免死循环。
            next_marker = int(resp.get("NextPartNumberMarker") or 0)
            if not part_marker < next_marker <= MAX_MULTIPART_PARTS:
                raise FileServiceError(status.HTTP_502_BAD_GATEWAY, "对象存储分片分页异常")
            part_marker = next_marker

        return completed_parts, total_size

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
        """初始化分片上传：支持秒传、断点续传和新建分片会话。"""
        # parent_id 兼容历史前端传参：可能是 int、str 或 None，这里先统一规范化。
        normalized_parent_id = self.core_file_service.normalize_parent_id(parent_id)
        task_parent_id = str(normalized_parent_id) if normalized_parent_id is not None else None

        # 初始化前先做容量校验，避免已经超额的用户继续拿到上传资格。
        if current_user.used_capacity + file_size > current_user.total_capacity:
            raise StorageCapacityExceededError()

        # 如果指定了父目录，需要确认该目录存在且属于当前用户。
        if normalized_parent_id is not None:
            parent_node = await self.repository.get_valid_parent_folder(
                db,
                parent_id=normalized_parent_id,
                user_id=current_user.id,
            )
            if parent_node is None:
                raise ParentFolderNotFoundError()

        # 续传始终先按账号核对已有任务，避免秒传短路导致远端会话残留。
        file_hash = file_hash.lower()
        existing_key = None
        if not upload_id:
            existing_key = await self.repository.get_reusable_object_key(
                db, user_id=current_user.id, file_hash=file_hash, size=file_size
            )
        if existing_key:
            file_suffix = Path(file_name).suffix.lower().lstrip(".")
            try:
                new_node = await self.repository.create_file_node(
                    db,
                    file_data={
                        "user_id": current_user.id,
                        "parent_id": normalized_parent_id,
                        "name": file_name,
                        "is_folder": False,
                        "ext": file_suffix,
                        "size": file_size,
                        "file_hash": file_hash,
                        "minio_obj_key": existing_key,
                    },
                )
                # 秒传虽然不需要重新上传物理文件，但用户的逻辑占用容量仍然要增加。
                updated = await self.repository.increase_user_used_capacity_atomically(
                    db,
                    user_id=current_user.id,
                    size=file_size,
                )
                if not updated:
                    raise StorageCapacityExceededError()
            except FileServiceError:
                raise
            except Exception as exc:
                logger.exception("FileTransactionFailedError in init_multipart_upload")
                raise FileTransactionFailedError() from exc

            return MultipartInitData(
                status="fast_uploaded",
                file_id=new_node.id,
            )

        # 没有命中秒传时，进入真正的 multipart 流程。
        object_key: str
        active_upload_id: str
        # 标记本次是否新建了远端分片会话。
        # 后面如果初始化过程失败，只有新建会话的情况才需要主动回滚远端状态。
        created_new_upload_session = False

        if upload_id:
            # 前端传 upload_id 代表希望“断点续传”。
            # 这里不是盲目信任 upload_id，而是回库核对这次上传的关键参数是否一致。
            task = await self.repository.get_upload_task_by_upload_id(
                db,
                upload_id=upload_id,
                user_id=str(current_user.id),
            )
            if task is None:
                raise FileServiceError(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="upload_id 已失效",
                )

            if (
                task.file_hash.lower() != file_hash
                or int(task.file_size) != int(file_size)
                or int(task.total_parts) != int(total_parts)
                or task.parent_id != task_parent_id
            ):
                raise FileServiceError(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="upload_id 对应的任务参数不匹配，请重新初始化上传",
                )

            object_key = task.object_key
            active_upload_id = task.upload_id
        else:
            # 新上传时先在对象存储创建 multipart 会话，得到 upload_id。
            # upload_id 是后续上传分片、查询分片、合并分片、取消分片的核心标识。
            object_key = f"{current_user.id}/{uuid4().hex}"
            try:
                create_resp = await run_in_threadpool(
                    s3_client.create_multipart_upload,
                    Bucket=settings.MINIO_BUCKET,
                    Key=object_key,
                    ContentType=mimetypes.guess_type(file_name)[0] or "application/octet-stream",
                )
                active_upload_id = str(create_resp["UploadId"])
                created_new_upload_session = True
            except (BotoCoreError, ClientError) as exc:
                raise PhysicalUploadFailedError() from exc

            try:
                # 将上传会话写入本地数据库，便于断点续传时找回任务上下文。
                await self.repository.create_upload_task(
                    db,
                    task_data={
                        "upload_id": active_upload_id,
                        "object_key": object_key,
                        "file_name": file_name,
                        "file_size": file_size,
                        "file_hash": file_hash,
                        "total_parts": total_parts,
                        "parent_id": task_parent_id,
                        "user_id": str(current_user.id),
                    },
                )
            except Exception as exc:
                try:
                    # 远端会话已创建，但本地任务落库失败时，必须尽量回滚远端会话，避免留下脏的 multipart。
                    await run_in_threadpool(
                        s3_client.abort_multipart_upload,
                        Bucket=settings.MINIO_BUCKET,
                        Key=object_key,
                        UploadId=active_upload_id,
                    )
                except Exception:
                    logger.exception(
                        "abort_multipart_upload failed after task create error, upload_id=%s",
                        active_upload_id,
                    )
                raise FileTransactionFailedError() from exc

        try:
            # 断点续传的关键：返回“对象存储里已经成功的分片”给前端。
            # 前端据此只上传缺失分片，避免重复上传已经存在的数据。
            completed_parts, _ = await self._list_completed_multipart_parts(
                object_key=object_key,
                upload_id=active_upload_id,
            )
        except (BotoCoreError, ClientError, FileServiceError) as exc:
            if created_new_upload_session:
                try:
                    # 如果是本次刚创建的新会话，且 list_parts 立即失败，说明初始化流程不完整，直接回滚更安全。
                    await run_in_threadpool(
                        s3_client.abort_multipart_upload,
                        Bucket=settings.MINIO_BUCKET,
                        Key=object_key,
                        UploadId=active_upload_id,
                    )
                except Exception:
                    logger.exception(
                        "abort_multipart_upload failed after list_parts error, upload_id=%s",
                        active_upload_id,
                    )
            raise FileServiceError(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="获取已上传分片失败",
            ) from exc

        completed_numbers = {part.part_number for part in completed_parts}

        # 只给“未完成”的分片生成预签名 URL，已经成功上传的分片不重复发地址。
        presigned_urls: list[MultipartPresignedPartData] = []
        try:
            for part_num in range(1, total_parts + 1):
                if part_num in completed_numbers:
                    continue
                # 前端随后会直接使用这个 URL 把指定 part 上传到 MinIO，
                # 上传数据本身不会经过业务后端。
                url = await run_in_threadpool(
                    s3_client.generate_presigned_url,
                    ClientMethod="upload_part",
                    Params={
                        "Bucket": settings.MINIO_BUCKET,
                        "Key": object_key,
                        "UploadId": active_upload_id,
                        "PartNumber": part_num,
                    },
                    ExpiresIn=3600,
                )
                presigned_urls.append(
                    MultipartPresignedPartData(
                        part_number=part_num,
                        url=str(url),
                    )
                )
        except (BotoCoreError, ClientError) as exc:
            if created_new_upload_session:
                try:
                    # 如果连预签名都生成失败，且会话是本次新建的，就把远端 multipart 一并清掉。
                    await run_in_threadpool(
                        s3_client.abort_multipart_upload,
                        Bucket=settings.MINIO_BUCKET,
                        Key=object_key,
                        UploadId=active_upload_id,
                    )
                except Exception:
                    logger.exception(
                        "abort_multipart_upload failed after presign error, upload_id=%s",
                        active_upload_id,
                    )
            raise FileServiceError(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="分片上传地址生成失败",
            ) from exc

        # 正常返回 upload_id、未完成分片的直传地址、以及已完成分片列表。
        # 前端据此可以支持首次上传和断点续传两种场景。
        return MultipartInitData(
            upload_id=active_upload_id,
            presigned_urls=presigned_urls,
            completed_parts=completed_parts,
        )

    async def complete_multipart_upload(
        self,
        *,
        db: AsyncSession,
        current_user: User,
        upload_id: str,
        parts: list[MultipartCompletePartRequest],
    ) -> MultipartCompleteData:
        """完成分片上传：合并分片、写入 file_nodes、清理 upload_tasks。"""
        # complete 必须建立在已有上传任务之上；如果 upload_id 已丢失或被清理，直接报错。
        task = await self.repository.get_upload_task_by_upload_id(
            db,
            upload_id=upload_id,
            user_id=str(current_user.id),
        )
        if task is None:
            raise FileServiceError(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="upload_id 不存在",
            )

        if len(parts) != task.total_parts:
            raise FileServiceError(status.HTTP_400_BAD_REQUEST, "请先上传全部分片")

        # 前端回传的是每个分片的 part_number 和 etag。
        # 这里统一做格式化和校验，构造出 S3 complete 接口需要的 Parts 结构。
        requested_etags: dict[int, str] = {}
        for part in parts:
            part_number = int(part.part_number)
            etag = str(part.etag).strip()
            if part_number < 1 or part_number > int(task.total_parts):
                raise FileServiceError(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="parts 中存在非法 part_number",
                )
            if part_number in requested_etags:
                raise FileServiceError(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="parts 中存在重复的 part_number",
                )
            if not etag:
                raise FileServiceError(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="parts 中存在空 etag",
                )
            requested_etags[part_number] = etag

        file_size = int(task.file_size)
        # 合并前再次校验容量，避免初始化后到完成前这段时间内用户容量被其他操作占满。
        if current_user.used_capacity + file_size > current_user.total_capacity:
            raise StorageCapacityExceededError()

        # 完成时再次确认目标父目录仍然存在，防止用户在上传期间把父目录删掉。
        normalized_parent_id = self.core_file_service.normalize_parent_id(task.parent_id)
        if normalized_parent_id is not None:
            parent_node = await self.repository.get_valid_parent_folder(
                db,
                parent_id=normalized_parent_id,
                user_id=current_user.id,
            )
            if parent_node is None:
                raise ParentFolderNotFoundError()

        try:
            stored_parts, stored_size = await self._list_completed_multipart_parts(
                object_key=task.object_key, upload_id=upload_id
            )
        except (BotoCoreError, ClientError) as exc:
            raise FileServiceError(status.HTTP_502_BAD_GATEWAY, "获取已上传分片失败") from exc

        stored_etags = {part.part_number: part.etag for part in stored_parts}
        if len(stored_parts) != task.total_parts or stored_etags.keys() != requested_etags.keys():
            raise FileServiceError(status.HTTP_400_BAD_REQUEST, "对象存储中的分片不完整")
        if stored_size != file_size:
            raise FileServiceError(status.HTTP_400_BAD_REQUEST, "分片总大小与声明的文件大小不一致")
        normalized_parts = []
        for number, actual in sorted(stored_etags.items()):
            if not actual or actual.strip('"') != requested_etags[number].strip('"'):
                raise FileServiceError(status.HTTP_400_BAD_REQUEST, "分片 ETag 已变更，请重新获取分片状态")
            normalized_parts.append({"PartNumber": number, "ETag": actual})

        try:
            # 通知对象存储把之前上传的所有 part 按顺序合并为最终对象。
            await run_in_threadpool(
                s3_client.complete_multipart_upload,
                Bucket=settings.MINIO_BUCKET,
                Key=task.object_key,
                UploadId=upload_id,
                MultipartUpload={"Parts": normalized_parts},
            )
        except (BotoCoreError, ClientError) as exc:
            raise FileServiceError(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="分片合并失败",
            ) from exc

        file_suffix = Path(task.file_name or "").suffix.lower().lstrip(".")
        try:
            # 对象存储合并成功后，才在业务数据库里创建逻辑文件记录。
            file_node = await self.repository.create_file_node(
                db,
                file_data={
                    "user_id": current_user.id,
                    "parent_id": normalized_parent_id,
                    "name": task.file_name,
                    "is_folder": False,
                    "ext": file_suffix,
                    "size": file_size,
                    "file_hash": task.file_hash.lower(),
                    "minio_obj_key": task.object_key,
                },
            )
            # 逻辑文件创建成功后，再原子增加用户容量。
            updated = await self.repository.increase_user_used_capacity_atomically(
                db,
                user_id=current_user.id,
                size=file_size,
            )
            if not updated:
                raise StorageCapacityExceededError()

            # 任务已经完成，upload_tasks 只保留“进行中”的会话，因此这里删除临时任务记录。
            await db.delete(task)
            await db.commit()
        except FileServiceError:
            await db.rollback()
            raise
        except Exception as exc:
            await db.rollback()
            # 注意：此时对象存储可能已经完成合并，但数据库事务失败。
            # 这里选择抛出事务异常，由上层做补偿或人工排查。
            logger.exception("FileTransactionFailedError in complete_multipart_upload")
            raise FileTransactionFailedError() from exc

        return MultipartCompleteData(file_id=file_node.id)

    async def abort_multipart_upload(
        self,
        *,
        db: AsyncSession,
        current_user: User,
        upload_id: str,
    ) -> MultipartAbortData:
        """取消分片上传，并删除上传任务记录。"""
        # abort 设计为幂等：如果任务不存在，直接返回 success，方便前端重复调用。
        task = await self.repository.get_upload_task_by_upload_id(
            db,
            upload_id=upload_id,
            user_id=str(current_user.id),
        )
        if task is None:
            return MultipartAbortData(success=True)

        try:
            # 先尝试通知对象存储取消 multipart，会释放已上传但未合并的临时分片。
            await run_in_threadpool(
                s3_client.abort_multipart_upload,
                Bucket=settings.MINIO_BUCKET,
                Key=task.object_key,
                UploadId=upload_id,
            )
        except Exception as exc:
            # 即便远端清理失败，也继续删除本地任务，避免前端永远卡在“进行中”状态。
            logger.warning(
                "S3 abort_multipart_upload failed, upload_id=%s, err=%s",
                upload_id,
                exc,
            )

        try:
            # 本地任务删除成功后，这个 upload_id 就不再可用于继续上传。
            await db.delete(task)
            await db.commit()
        except Exception as exc:
            await db.rollback()
            logger.exception("FileTransactionFailedError in abort_multipart")
            raise FileTransactionFailedError() from exc

        return MultipartAbortData(success=True)
