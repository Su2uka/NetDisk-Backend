"""用户业务服务。"""

from models.user import User
from repositories.user_repository import user_repository
from schemas.user import UserMeData


class UserService:
    """用户信息组装服务。"""

    def __init__(self):
        self.repository = user_repository

    def build_me_data(self, user: User) -> UserMeData:
        """将用户模型映射为 /users/me 响应数据。"""
        return UserMeData.model_validate(user)


user_service = UserService()
