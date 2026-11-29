"""Common Response Schemas

通用响应模型定义。
"""

from typing import Any

from pydantic import BaseModel


class SuccessResponse(BaseModel):
    """通用成功响应"""

    success: bool = True
    message: str = "操作成功"
    data: dict[str, Any] | None = None


class ErrorResponse(BaseModel):
    """通用错误响应"""

    success: bool = False
    error: str
    message: str
    detail: dict[str, Any] | None = None
