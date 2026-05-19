"""收藏相关请求/响应模型。"""

from pydantic import BaseModel, Field, field_validator


class FavoriteListItemData(BaseModel):
    """收藏列表中的文件/文件夹条目。"""

    id: int
    name: str
    is_folder: bool
    size: int
    parent_id: int | None
    created_at: str
    updated_at: str


class FavoriteListData(BaseModel):
    """收藏列表响应数据。"""

    files: list[FavoriteListItemData]
    has_more: bool


class FavoriteAddRequest(BaseModel):
    """添加收藏请求体。"""

    file_id: int = Field(..., ge=1)


class FavoriteFileData(BaseModel):
    """收藏操作响应数据。"""

    file_id: int


class FavoriteBatchRemoveRequest(BaseModel):
    """批量取消收藏请求体。"""

    file_ids: list[int] = Field(..., min_length=1)

    @field_validator("file_ids")
    @classmethod
    def validate_file_ids(cls, value: list[int]) -> list[int]:
        normalized: list[int] = []
        seen: set[int] = set()
        for item in value:
            file_id = int(item)
            if file_id <= 0:
                raise ValueError("file_ids 必须为正整数列表")
            if file_id in seen:
                continue
            normalized.append(file_id)
            seen.add(file_id)
        return normalized


class FavoriteBatchRemoveFailedItem(BaseModel):
    """批量取消收藏失败项。"""

    id: int
    reason: str


class FavoriteBatchRemoveData(BaseModel):
    """批量取消收藏响应数据。"""

    removed_count: int
    removed_ids: list[int]
    failed: list[FavoriteBatchRemoveFailedItem] | None = None
