"""用户 ORM 模型。"""

from sqlalchemy import BigInteger, Column, DateTime, Integer, SmallInteger, String

from core.database import Base


class User(Base):
    """用户表模型。"""

    __tablename__ = "users"

    # 核心身份字段
    id = Column(Integer, primary_key=True, index=True, autoincrement=True, comment="用户主键 ID")
    email = Column(String(255), unique=True, index=True, nullable=False, comment="登录账号/邮箱")
    password_hash = Column(String(255), nullable=False, comment="密码哈希")
    username = Column(String(50), nullable=True, comment="显示名称")

    # 存储容量字段（单位：Byte）
    # 默认分配 10GB: 10 * 1024 * 1024 * 1024 = 10737418240
    total_capacity = Column(BigInteger, default=10737418240, nullable=False, comment="总容量（Byte）")
    used_capacity = Column(BigInteger, default=0, nullable=False, comment="已用容量（Byte）")

    # 权限与状态字段
    status = Column(SmallInteger, default=1, nullable=False, comment="状态：1=正常，0=禁用")
    is_admin = Column(SmallInteger, default=0, nullable=False, comment="角色：0=普通用户，1=管理员")

    # 审计与扩展字段
    avatar = Column(String(255), nullable=True, comment="用户头像 URL")
    last_login_at = Column(DateTime(timezone=True), nullable=True, comment="最后登录时间")
