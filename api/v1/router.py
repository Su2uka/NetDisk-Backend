"""API v1 路由聚合模块。"""

from fastapi import APIRouter

from api.v1.endpoints import auth_router, favorites_router, shares_router, users_router
from api.v1.endpoints.files import router as files_router
from api.v1.endpoints.workspace import router as workspace_router

# 第一版总路由，用于聚合该版本下的所有子路由。
api_v1_router = APIRouter()
api_v1_router.include_router(auth_router)
api_v1_router.include_router(users_router)
api_v1_router.include_router(favorites_router)
api_v1_router.include_router(shares_router)
api_v1_router.include_router(files_router)
api_v1_router.include_router(workspace_router)
