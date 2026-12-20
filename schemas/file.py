"""文件相关请求/响应模型。"""

from fastapi import File, Form, UploadFile
from pydantic import BaseModel, ConfigDict, Field

MAX_MULTIPART_PARTS = 10_000
SHA256_PATTERN = r"^[0-9a-fA-F]{64}$"


class FileUploadRequest:
    """文件上传请求体（multipart/form-data）。"""

    def __init__(
        self,
        file: UploadFile = File(...),
        parent_id: int | None = Form(default=None),
        file_hash: str = Form(..., pattern=SHA256_PATTERN),
    ) -> None:
        self.file = file
        self.parent_id = parent_id
        self.file_hash = file_hash


class FolderCreateRequest(BaseModel):
    """新建文件夹请求体。"""

    name: str = Field(min_length=1, max_length=255)
    parent_id: int | None = None


class MultipartInitRequest(BaseModel):
    """分片上传初始化请求体（JSON）。"""

    file_name: str = Field(min_length=1, max_length=255)
    file_size: int = Field(gt=0)
    total_parts: int = Field(ge=1, le=MAX_MULTIPART_PARTS)
    file_hash: str = Field(pattern=SHA256_PATTERN)
    # 兼容历史前端/样例：允许字符串或数字；服务层会统一解析并校验父目录是否存在。
    parent_id: int | str | None = None
    # 断点续传时传入；新上传时留空。
    upload_id: str | None = Field(default=None, max_length=255)


class MultipartPresignedPartData(BaseModel):
    """待上传分片的预签名 URL。"""

    part_number: int
    url: str


class MultipartCompletedPartData(BaseModel):
    """对象存储已存在的分片信息（来自 list_parts 真实状态）。"""

    part_number: int
    etag: str


class MultipartInitData(BaseModel):
    """分片上传初始化响应数据。"""

    # 秒传命中时返回：status=fast_uploaded + file_id。
    status: str | None = None
    file_id: int | None = None

    # 正常分片流程返回：upload_id + 分片 URL 列表 + 已完成分片列表。
    upload_id: str | None = None
    presigned_urls: list[MultipartPresignedPartData] = Field(default_factory=list)
    completed_parts: list[MultipartCompletedPartData] = Field(default_factory=list)


class MultipartCompletePartRequest(BaseModel):
    """分片合并请求中的单个分片项。"""

    part_number: int = Field(ge=1, le=MAX_MULTIPART_PARTS)
    etag: str = Field(min_length=1, max_length=255)


class MultipartCompleteRequest(BaseModel):
    """分片上传完成请求体（JSON）。"""

    upload_id: str = Field(min_length=1, max_length=255)
    parts: list[MultipartCompletePartRequest] = Field(min_length=1, max_length=MAX_MULTIPART_PARTS)


class MultipartCompleteData(BaseModel):
    """分片上传完成响应数据。"""

    file_id: int


class MultipartAbortData(BaseModel):
    """分片上传取消响应数据。"""

    success: bool


class FileByCategoryItemData(BaseModel):
    """按分类检索时的单个文件项。"""

    id: int
    name: str
    is_folder: bool
    size: int
    ext: str | None
    parent_id: int | None
    created_at: str
    updated_at: str


class FileByCategoryData(BaseModel):
    """按分类检索响应数据。"""

    files: list[FileByCategoryItemData]


class FileUploadData(BaseModel):
    """文件上传成功后的返回数据。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    parent_id: int | None
    size: int
    file_hash: str | None
    minio_obj_key: str | None


class FolderCreateData(BaseModel):
    """新建文件夹成功后的返回数据。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    parent_id: int | None
    is_folder: bool


class FileListItemData(BaseModel):
    """目录列表中的文件/文件夹条目。"""

    id: int
    name: str
    is_folder: bool
    size: int
    created_at: str
    updated_at: str


class FileListData(BaseModel):
    """目录列表响应数据。"""

    files: list[FileListItemData]
    has_more: bool
    total: int


class FileSearchItemData(BaseModel):
    """搜索结果中的单个文件/文件夹条目。"""

    id: int
    name: str
    parent_id: int | None
    is_folder: bool
    size: int
    ext: str | None
    created_at: str
    updated_at: str


class FileSearchData(BaseModel):
    """文件搜索响应数据。"""

    files: list[FileSearchItemData]
    has_more: bool
    total: int


class TrashListItemData(BaseModel):
    """回收站列表中的单个节点数据。"""

    id: int
    name: str
    parent_id: int | None
    is_folder: bool
    size: int
    deleted_at: str
    delete_batch_id: str | None


class TrashListData(BaseModel):
    """回收站列表响应数据。"""

    files: list[TrashListItemData]


class FileDownloadUrlData(BaseModel):
    """文件下载链接响应数据。"""

    # 临时预签名直链（带过期时间），客户端应尽快使用。
    download_url: str


class FilePreviewUrlData(BaseModel):
    """文件预览链接响应数据。"""

    preview_url: str
    media_type: str
    mime_type: str
    file_name: str


class DownloadTreeFileItemData(BaseModel):
    """文件夹下载树中的单个文件项。"""

    file_id: int
    relative_path: str
    size: int


class DownloadTreeData(BaseModel):
    """文件夹打包下载树响应数据。"""

    root_folder_name: str
    files: list[DownloadTreeFileItemData]


class FolderPathItemData(BaseModel):
    """面包屑路径中的单个目录节点。"""

    id: int
    name: str


class FolderPathData(BaseModel):
    """前往文件位置（空降）时的目录面包屑路径。"""

    path: list[FolderPathItemData]


class TrashMoveData(BaseModel):
    """移入回收站响应数据。"""

    file_id: int
    affected_count: int
    delete_batch_id: str | None
    already_in_trash: bool


class RestoreData(BaseModel):
    """从回收站恢复响应数据。"""

    file_id: int
    affected_count: int
    already_restored: bool
    restored_to_root: bool
    was_renamed: bool
    new_name: str


class PermanentDeleteData(BaseModel):
    """彻底删除响应数据。"""

    file_id: int
    deleted_count: int
    freed_size: int
    minio_deleted_key_count: int


class TrashClearData(BaseModel):
    """一键清空回收站响应数据。"""

    deleted_count: int
    deleted_file_count: int
    freed_size: int
    minio_deleted_key_count: int


class TrashCleanupStatsData(BaseModel):
    cleaned_top_level_count: int
    deleted_node_count: int
    deleted_file_bytes: int
    minio_deleted_key_count: int


class TrashRestoreAllData(BaseModel):
    """恢复全部回收站节点后的聚合统计结果。"""

    total_restored_nodes: int
    top_level_count: int
    conflict_renamed_count: int
    fallback_to_root_count: int


class FileRenameRequest(BaseModel):
    """文件/文件夹重命名请求体。"""

    name: str = Field(min_length=1, max_length=255)


class FileRenameData(BaseModel):
    """重命名成功后的返回数据。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    is_folder: bool
    ext: str | None = None
