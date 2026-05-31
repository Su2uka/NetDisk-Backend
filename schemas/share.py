"""分享模块请求/响应模型。"""

from datetime import datetime

from pydantic import BaseModel, Field, field_validator


class ShareCreateRequest(BaseModel):
    """创建分享口令请求体。"""

    # 要分享的根节点（文件或文件夹）ID
    file_id: int = Field(..., ge=1)
    # 过期天数：0=永久有效；其余仅允许 1/7/30
    expire_days: int = Field(default=7)
    # 是否需要提取码：true 生成 4 位码，false 公开分享
    need_extract_code: bool = True

    @field_validator("expire_days")
    @classmethod
    def validate_expire_days(cls, value: int) -> int:
        """约束过期策略，避免出现未定义的业务分支。"""
        if value not in {0, 1, 7, 30}:
            raise ValueError("expire_days 仅支持 0/1/7/30")
        return value


class ShareCreateData(BaseModel):
    """创建分享返回数据。"""

    share_key: str
    extract_code: str | None = None
    expire_at: datetime | None = None
    clipboard_text: str


class ShareListItemData(BaseModel):
    """褰撳墠鐢ㄦ埛鍒嗕韩鍒楄〃涓殑鍗曟潯璁板綍銆?"""

    id: int
    share_key: str
    file_id: int
    name: str
    is_folder: bool
    view_count: int
    save_count: int
    created_at: str
    expire_at: str | None
    is_cancelled: bool
    status: str


class ShareListData(BaseModel):
    """褰撳墠鐢ㄦ埛鍒嗕韩鍒楄〃鍝嶅簲鏁版嵁銆?"""

    shares: list[ShareListItemData]
    has_more: bool
    total: int


class ShareCredentialsData(BaseModel):
    """鍒嗕韩鑰呮煡鐪嬭嚜宸卞垎浜殑鍙ｄ护涓庢彁鍙栫爜銆?"""

    id: int
    share_key: str
    extract_code: str | None = None


class ShareCancelData(BaseModel):
    """鍙栨秷鍗曚釜鍒嗕韩鍝嶅簲鏁版嵁銆?"""

    id: int
    status: str


class ShareBatchCancelRequest(BaseModel):
    """鎵归噺鍙栨秷鍒嗕韩璇锋眰浣撱€?"""

    share_ids: list[int] = Field(..., min_length=1)

    @field_validator("share_ids")
    @classmethod
    def validate_share_ids(cls, value: list[int]) -> list[int]:
        normalized: list[int] = []
        seen: set[int] = set()
        for item in value:
            share_id = int(item)
            if share_id <= 0:
                raise ValueError("share_ids 必须为正整数列表")
            if share_id in seen:
                continue
            normalized.append(share_id)
            seen.add(share_id)
        return normalized


class ShareBatchCancelFailedItem(BaseModel):
    """鎵归噺鍙栨秷澶辫触椤广€?"""

    id: int
    reason: str


class ShareBatchCancelData(BaseModel):
    """鎵归噺鍙栨秷鍒嗕韩鍝嶅簲鏁版嵁銆?"""

    cancelled_count: int
    cancelled_ids: list[int]
    failed: list[ShareBatchCancelFailedItem] | None = None


class ShareVerifyRequest(BaseModel):
    """校验分享口令请求体。"""

    # 公开分享可不传；私密分享必须传正确提取码
    extract_code: str | None = None


class ShareSharerInfo(BaseModel):
    """分享者展示信息。"""

    nickname: str
    avatar: str | None = None
    id: int


class ShareRootFileInfo(BaseModel):
    """分享根节点信息。"""

    file_id: int
    name: str
    is_folder: bool


class ShareVerifyData(BaseModel):
    """校验成功后下发的访问凭证。"""

    share_token: str
    sharer_info: ShareSharerInfo
    root_file: ShareRootFileInfo


class SharedFileListItem(BaseModel):
    """分享浏览视图中的单个文件项。"""

    file_id: int
    name: str
    is_folder: bool
    size: int


class ShareSaveRequest(BaseModel):
    """一键转存请求体。"""

    # 希望转存的源文件/文件夹 ID 列表（来自分享视图）
    source_file_ids: list[int] = Field(..., min_length=1)
    # 目标目录：0 表示接收者自己的根目录
    target_parent_id: int = Field(default=0, ge=0)

    @field_validator("source_file_ids")
    @classmethod
    def validate_source_file_ids(cls, value: list[int]) -> list[int]:
        """统一校验 source ID，提前拦截脏输入。"""
        normalized = [int(item) for item in value]
        if any(item <= 0 for item in normalized):
            raise ValueError("source_file_ids 必须为正整数列表")
        return normalized


class ShareSaveData(BaseModel):
    """一键转存响应数据。"""

    saved_count: int
