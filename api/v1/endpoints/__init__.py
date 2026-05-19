"""api.v1.endpoints 包初始化文件。"""

from api.v1.endpoints.auth import router as auth_router
from api.v1.endpoints.favorites import router as favorites_router
from api.v1.endpoints.router_files import router as files_router
from api.v1.endpoints.router_multipart import router as multipart_router
from api.v1.endpoints.shares import router as shares_router
from api.v1.endpoints.router_trash import router as trash_router
from api.v1.endpoints.users import router as users_router

__all__ = [
    "auth_router",
    "users_router",
    "favorites_router",
    "files_router",
    "trash_router",
    "multipart_router",
    "shares_router",
]
