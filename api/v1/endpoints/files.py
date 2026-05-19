"""文件路由兼容聚合模块。"""

from fastapi import APIRouter

from api.v1.endpoints.router_files import router as files_router
from api.v1.endpoints.router_multipart import router as multipart_router
from api.v1.endpoints.router_trash import router as trash_router

router = APIRouter()
router.include_router(files_router)
router.include_router(trash_router)
router.include_router(multipart_router)

