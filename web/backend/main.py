"""FastAPI Main Application

Web UI 后端主入口。

说明：原项目（``F:\\programing\\Embedding``）的这个文件**已丢失**，只剩一个
``__pycache__/main.cpython-313.pyc``。本文件是依据该 pyc 的字节码常量与调用序列
还原并适配的，所以整体形状与原版一致：

* ``FastAPI(title="Embedding Web UI", description=..., version="0.1.0", lifespan=...)``
* ``CORSMiddleware(allow_origins=settings.cors_origins, allow_credentials=True,
  allow_methods=["*"], allow_headers=["*"])``
* ``GET /meta`` 返回服务名/版本/docs 路径，``GET /health`` 健康检查
* ``include_router(user_router, prefix=settings.api_prefix)`` 与 admin 同理
* 前端产物存在时挂到 ``/``（``mount_frontend(app, FRONTEND_DIST)``）——**页面占首页**，
  原来的元信息 JSON 因此挪到 ``/meta``
* ``uvicorn.run("web.backend.main:app", host=..., port=8001)``

**app 由 ``create_app(dist_dir)`` 构造**：把「挂哪个目录」变成参数，测试才能在没有构建产物的
环境里也验证「主应用真的挂了页面」——之前那版是模块级副作用，产物不存在时只能 skip。

本仓库的适配：启动时用 ``init_app_context`` 把 ``settings`` 里的 Qdrant 与
doc_store 路径接到共享 ``AppContext`` 上（默认本地模式，不再默认连 server）。
**本服务是存储的唯一所有者**——MCP 与 CLI 都是本服务的 HTTP 客户端（见 README「架构」一节）。

运行::

    .\\.venv\\Scripts\\python.exe -m web.backend.main
    # 或
    uv run uvicorn web.backend.main:app --host 0.0.0.0 --port 8001
"""

import sys
from contextlib import asynccontextmanager
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from web.backend.config import settings
from web.backend.routers import admin_router, user_router
from web.backend.schemas.common import ErrorResponse

ERROR_RESPONSES = {
    400: {"model": ErrorResponse, "description": "请求参数错误"},
    404: {"model": ErrorResponse, "description": "资源不存在"},
    500: {"model": ErrorResponse, "description": "服务内部错误"},
}

#: 前端构建产物目录（``npm run build`` 的输出；仓库里不进 git）
FRONTEND_DIST = Path(__file__).parent.parent / "frontend" / "dist"

#: 应用级路由（都在 ``/api`` 前缀之外）
meta_router = APIRouter(tags=["meta"])


@asynccontextmanager
async def lifespan(app: FastAPI):
    """启动时把配置接到共享 AppContext，关闭时释放模型与存储句柄。"""
    from src.app_context import init_app_context

    ctx = init_app_context(
        qdrant_path=settings.qdrant_path,
        qdrant_url=settings.qdrant_url,
        doc_store_path=settings.doc_store_path,
    )

    mode = ctx.qdrant_url or ctx.qdrant_path
    print("Starting Embedding Web UI...")
    print(f"  嵌入后端:     {settings.backend_name}（{settings.vector_size} 维）")
    print(f"  Qdrant:       {mode}{'（server 模式）' if ctx.qdrant_url else '（本地模式，独占锁）'}")
    print(f"  文档存储:     {settings.get_doc_store_path()}")
    print(f"  默认集合:     {settings.default_collection}")
    print(f"  API 前缀:     {settings.api_prefix}   文档: /docs")
    print(f"  对外地址:     {settings.public_image_base_url}")
    print("  MCP/CLI 通过本服务访问存储： EMBEDDING_API_URL="
          f"{settings.client_api_url}")

    yield

    ctx.close()  # 释放 ONNX 会话 / SQLite / Qdrant 文件句柄
    print("Shutting down Embedding Web UI...")


@meta_router.get("/meta")
async def meta() -> dict[str, str]:
    """服务元信息。

    页面（``web/frontend/dist``）占用了 ``/``，所以这段 JSON 挪到这里：
    机器可读的握手信息与「人打开首页看到的界面」不该抢同一个地址。
    """
    return {"name": "Embedding Web UI", "version": "0.1.0", "docs": "/docs"}


@meta_router.get("/health")
async def health_check() -> dict[str, object]:
    """健康检查（含后端与维度，便于探活时确认配置）"""
    from src.app_context import get_app_context

    ctx = get_app_context()
    return {
        "status": "ok",
        "backend": settings.backend_name,
        "vector_size": settings.vector_size,
        "qdrant": ctx.qdrant_url or ctx.qdrant_path,
        "doc_store": settings.doc_store_path,
        "api_prefix": settings.api_prefix,
    }


def mount_frontend(app: FastAPI, dist_dir: Path) -> bool:
    """把前端构建产物挂到 ``/``（单页应用，无客户端路由）。

    必须在所有 API 路由注册**之后**调用：Starlette 按注册顺序匹配，先匹配先赢，
    所以 ``/api/**``、``/health``、``/meta``、``/docs`` 仍由各自的路由处理，其余路径才落到静态文件。

    Args:
        app: FastAPI 应用实例
        dist_dir: 构建产物目录（含 ``index.html``）

    Returns:
        是否挂载成功。目录不存在时返回 False（开发模式只跑 API、还没构建前端时是正常状态）。
    """
    if not dist_dir.is_dir():
        return False
    app.mount("/", StaticFiles(directory=str(dist_dir), html=True), name="static")
    return True


def create_app(dist_dir: Path = FRONTEND_DIST) -> FastAPI:
    """构造应用：路由 → 业务路由 → 静态托管（顺序即匹配优先级）。

    Args:
        dist_dir: 前端产物目录；不存在时不挂载（``/`` 退回 404）

    Returns:
        配置好的 FastAPI 实例
    """
    app = FastAPI(
        title="Embedding Web UI",
        description="文件编码系统管理后台",
        version="0.1.0",
        lifespan=lifespan,
        responses=ERROR_RESPONSES,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(meta_router)
    app.include_router(user_router, prefix=settings.api_prefix)
    app.include_router(admin_router, prefix=settings.api_prefix)
    mount_frontend(app, dist_dir)
    return app


app = create_app()


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "web.backend.main:app",
        host=settings.api_host,
        port=settings.api_port,
    )
