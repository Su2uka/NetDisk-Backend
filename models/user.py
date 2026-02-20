from sqlalchemy import BigInteger, Column, DateTime, Integer, SmallInteger, String
from sqlalchemy.sql import func

from core.database import Base


class User(Base):
    """用户表模型。"""

    __tablename__ = "users"

    # 1) 核心身份字段
    id = Column(Integer, primary_key=True, index=True, autoincrement=True, comment="用户主键 ID")
    email = Column(String(255), unique=True, index=True, nullable=False, comment="登录账号/邮箱")
    password_hash = Column(String(255), nullable=False, comment="密码哈希")
    username = Column(String(50), nullable=True, comment="显示名称")

    # 2) 存储容量字段（单位：Byte）
    # 默认分配 10GB: 10 * 1024 * 1024 * 1024 = 10737418240
    total_capacity = Column(BigInteger, default=10737418240, nullable=False, comment="总容量（Byte）")
    used_capacity = Column(BigInteger, default=0, nullable=False, comment="已用容量（Byte）")

    # 3) 权限与状态字段
    status = Column(SmallInteger, default=1, nullable=False, comment="状态：1=正常，0=禁用")
    is_admin = Column(SmallInteger, default=0, nullable=False, comment="角色：0=普通用户，1=管理员")

    # 4) 审计与扩展字段
    avatar = Column(String(255), nullable=True, comment="用户头像 URL")
    # 由数据库自动填充创建时间
    created_at = Column(DateTime(timezone=True), server_default=func.now(), comment="创建时间")
    # 每次更新记录时自动刷新
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        comment="更新时间",
    )
    last_login_at = Column(DateTime(timezone=True), nullable=True, comment="最后登录时间")
