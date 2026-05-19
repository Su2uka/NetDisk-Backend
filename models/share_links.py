from datetime import datetime
from typing import Optional
from sqlalchemy import String, Integer, Boolean, DateTime, ForeignKey, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from core.database import Base

class ShareLink(Base):
    __tablename__ = "share_links"

    # 核心标识层
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True, comment="内部自增主键")
    share_key: Mapped[str] = mapped_column(
        String(16), unique=True, index=True, nullable=False,
        comment="对外的分享口令"
    )

    # 关联溯源层
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True,
        comment="是谁分享了这个文件"
    )
    file_id: Mapped[int] = mapped_column(
        ForeignKey("file_nodes.id", ondelete="CASCADE"), nullable=False, index=True,
        comment="分享的目标文件/文件夹 ID"
    )

    # 安全与生命周期层
    extract_code: Mapped[Optional[str]] = mapped_column(
        String(8), nullable=True,
        comment="提取码。如果允许公开分享则为 NULL"
    )
    expire_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True,
        comment="绝对过期时间。如果为 NULL 表示永久有效"
    )
    is_cancelled: Mapped[bool] = mapped_column(
        Boolean, default=False,
        comment="分享者是否主动撤销了该分享"
    )

    # 业务统计层
    view_count: Mapped[int] = mapped_column(Integer, default=0, comment="被查看次数")
    save_count: Mapped[int] = mapped_column(Integer, default=0, comment="被转存到网盘的次数")
    download_count: Mapped[int] = mapped_column(Integer, default=0, comment="被直接下载的次数")