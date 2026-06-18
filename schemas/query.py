"""Query parameter schemas used by GET endpoints."""

from typing import Literal

from pydantic import BaseModel, Field


FileSortBy = Literal["name", "created_at", "updated_at", "size"]
ShareSortBy = Literal["name", "view_count", "save_count", "created_at"]
SortOrder = Literal["asc", "desc"]


class FileListQuery(BaseModel):
    parent_id: int | None = None
    sort_by: FileSortBy = "created_at"
    order: SortOrder = "desc"
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=50, ge=1)


class FileSearchQuery(BaseModel):
    keyword: str = Field(..., min_length=1, max_length=255)
    include_folders: bool = True
    sort_by: FileSortBy = "updated_at"
    order: SortOrder = "desc"
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=20, ge=1, le=100)


class FavoriteListQuery(BaseModel):
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=50, ge=1)
    sort_by: FileSortBy = "created_at"
    order: SortOrder = "desc"


class ShareListQuery(BaseModel):
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=50, ge=1)
    sort_by: ShareSortBy = "created_at"
    order: SortOrder = "desc"


class TrashListQuery(BaseModel):
    skip: int = Field(default=0, ge=0)
    limit: int = Field(default=50, ge=1)
