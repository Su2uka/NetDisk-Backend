"""通过一次分类汇总和两次有界查询生成首页数据。"""

from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.file_categories import CATEGORY_EXTENSIONS
from models.file_nodes import FileNode
from schemas.workspace import CategoryUsage, WorkspaceFile, WorkspaceOverview

OVERVIEW_LIMIT = 10


async def get_workspace_overview(db: AsyncSession, *, user_id: int) -> WorkspaceOverview:
    """按文件节点统计逻辑容量，与用户配额的计算方式一致。"""
    ext = func.lower(FileNode.ext)
    bucket = case(
        (FileNode.is_deleted.is_(True), "trash"),
        (FileNode.is_folder.is_(True), "folder"),
        *((ext.in_(sorted(extensions)), key) for key, extensions in CATEGORY_EXTENSIONS.items()),
        else_="other",
    ).label("bucket")

    # 已删除目录下的文件也会软删除，只累计文件，避免重复计入目录大小。
    totals = select(bucket, func.count(), func.coalesce(func.sum(FileNode.size), 0)).where(
        FileNode.user_id == user_id,
        or_(
            FileNode.is_deleted.is_(False),
            and_(FileNode.is_deleted.is_(True), FileNode.is_folder.is_(False)),
        ),
    ).group_by(bucket)
    stats = {key: (count, int(size)) for key, count, size in await db.execute(totals)}
    categories = []
    for key in (*CATEGORY_EXTENSIONS, "other"):
        count, size = stats.get(key, (0, 0))
        categories.append(CategoryUsage(key=key, count=count, bytes=size))

    files = select(
        FileNode.id,
        FileNode.parent_id,
        FileNode.name,
        func.coalesce(FileNode.size, 0).label("size"),
        func.nullif(ext, "").label("ext"),
        FileNode.updated_at,
    ).where(
        FileNode.user_id == user_id,
        FileNode.is_folder.is_(False),
        FileNode.is_deleted.is_(False),
    ).limit(OVERVIEW_LIMIT)
    recent = await db.execute(files.order_by(FileNode.updated_at.desc(), FileNode.id.desc()))
    largest = await db.execute(files.order_by(FileNode.size.desc(), FileNode.id.desc()))
    return WorkspaceOverview(
        file_count=sum(category.count for category in categories),
        folder_count=stats.get("folder", (0, 0))[0],
        trash_bytes=stats.get("trash", (0, 0))[1],
        categories=categories,
        recent=[WorkspaceFile(**row) for row in recent.mappings()],
        largest=[WorkspaceFile(**row) for row in largest.mappings()],
    )
