"""通用响应模型。"""

from typing import Generic, Optional, TypeVar

from pydantic import BaseModel

T = TypeVar("T")


class ResponseSchema(BaseModel, Generic[T]):
    """统一业务响应结构。"""

    code: int = 200
    message: str = "成功"
    data: Optional[T] = None
