"""空间概览的响应结构。"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel


class CategoryUsage(BaseModel):
    key: Literal["image", "document", "video", "audio", "other"]
    count: int
    bytes: int


class WorkspaceFile(BaseModel):
    id: int
    parent_id: int | None
    name: str
    size: int
    ext: str | None
    updated_at: datetime


class WorkspaceOverview(BaseModel):
    file_count: int
    folder_count: int
    trash_bytes: int
    categories: list[CategoryUsage]
    recent: list[WorkspaceFile]
    largest: list[WorkspaceFile]
