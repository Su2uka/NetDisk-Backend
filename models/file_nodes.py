"""文件节点 ORM 模型。"""

from sqlalchemy import BigInteger, Boolean, Column, DateTime, ForeignKey, Integer, String
from sqlalchemy.orm import relationship

from core.database import Base


class FileNode(Base):
    """文件/文件夹统一节点表。"""

    __tablename__ = "file_nodes"

    # 基础身份信息
    id = Column(Integer, primary_key=True, index=True, autoincrement=True, comment="主键ID")
    user_id = Column(Integer, nullable=False, index=True, comment="归属用户ID")

    # 树状结构核心（支持无限层级嵌套）
    # 父节点 ID 为空（或约定为根）时，表示顶级文件/文件夹
    parent_id = Column(Integer, ForeignKey("file_nodes.id"), nullable=True, index=True, comment="父节点ID，NULL表示顶级节点")
    name = Column(String(255), nullable=False, comment="文件或文件夹名称")
    is_folder = Column(Boolean, default=False, nullable=False, comment="是否为文件夹")

    # 物理存储映射（通常在 is_folder=False 时有值）
    ext = Column(String(50), nullable=True, comment="文件扩展名")
    size = Column(BigInteger, default=0, comment="文件大小（字节）")
    file_hash = Column(String(128), index=True, comment="文件SHA-256哈希")
    minio_obj_key = Column(String(255), nullable=True, comment="MinIO对象键")

    # 业务状态标记
    is_starred = Column(Boolean, default=False, index=True, comment="是否已收藏")
    is_deleted = Column(Boolean, default=False, index=True, comment="是否进入回收站（软删除）")

    # 回收站
    deleted_at = Column(DateTime(timezone=True), nullable=True, comment="删除时间（回收站时间）")
    delete_batch_id = Column(String(36), index=True, nullable=True, comment="软删除批次号（UUID）")

    # 对象关系映射：可通过 node.children 获取当前节点的所有子节点
    children = relationship("FileNode", backref="parent", remote_side=[id])
