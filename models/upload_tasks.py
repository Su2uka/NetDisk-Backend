"""Upload task ORM model."""

from sqlalchemy import BigInteger, Column, Integer, String

from core.database import Base


class UploadTask(Base):
    """分段上传会话映射表"""

    __tablename__ = "upload_tasks"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True, comment="Primary key")
    upload_id = Column(String(255), unique=True, nullable=False, comment="S3 multipart upload id")
    object_key = Column(String(512), nullable=False, comment="MinIO object key")
    file_name = Column(String(255), nullable=False, comment="Original file name")
    file_size = Column(BigInteger, nullable=False, comment="File size in bytes")
    file_hash = Column(String(128), nullable=False, comment="SHA-256 hash")
    total_parts = Column(Integer, nullable=False, comment="Total chunk count")
    parent_id = Column(String(255), nullable=True, comment="Target folder id")
    user_id = Column(String(255), nullable=False, comment="Uploader user id")
