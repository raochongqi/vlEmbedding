"""MCP 服务 —— REST API 的纯 HTTP 代理。

架构（见 README「架构」一节）：

    MCP (8101)  ──HTTP──▶  REST (8001)  ──▶  Qdrant + doc_store + Embedder
    CLI         ──HTTP──┘                    （存储的唯一所有者）

本进程**不加载模型、不打开 Qdrant、不碰 SQLite**，只做 MCP ↔ REST 的协议翻译。
好处有两个：启动是毫秒级的；本地 Qdrant 的独占锁冲突（同一存储目录只允许一个
client）从根上消失——因为任何时刻只有一个写者。

服务地址由 ``EMBEDDING_API_URL`` 指定（默认 ``http://127.0.0.1:8001``）。
REST 不可达时工具调用会以 MCP 错误返回，不做本地回落——回落等于把刚消灭的
冲突场景又请回来，而且行为会变得不确定。

工具（2 个，**全是只读**）：

    query               - 向量相似度查询（唯一的数据入口）
    get_collection_info - 集合信息（只读）

三个刻意**没有**暴露的工具（实现都还在，只是没注册）：

* ``delete_file`` 已注释掉注册 —— 本服务要挂到 dataManager 的 ``mcp-server`` 后面，
  而那边是**只读面**（它的 README 写明"不写数据（只有读工具）"），破坏性工具不该
  从挂载进来的通道混进去。删除请走 ``DELETE /api/admin/files/{file_id}`` 或 web 界面。
  要恢复就把下面 ``delete_file`` 的 ``@mcp.tool(...)`` 装饰器取消注释。
* ``add_file`` 已注释掉注册 —— 目前没有验证过 agent 写入的可靠性，
  入库请走 REST 上传接口或前端。要恢复就把下面 ``add_file`` 的
  ``@mcp.tool()`` 装饰器取消注释。
* ``clear_collection`` 直接删掉了 —— 它一次抹掉整个库，交给 agent 太危险。

图片通道：**MCP 侧全部移除**（``get_node_image`` 工具与两个 ``image://`` 资源）。
调研结论是 MCP 的图片内容块在各客户端上行为互不一致，且存在把 base64 灌进
模型上下文的失败模式；唯一跨客户端可靠的是纯文本里的 HTTP URL —— 所以
``query`` 返回的 ``image_uris`` 是绝对可点开的 URL。
"""

from __future__ import annotations

import base64
import json
import os
from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP

# ToolAnnotations 只被 delete_file 的装饰器用到，而那个装饰器当前是**注释态**（见文件下半部分
# 的说明）。刻意保留这个 import，让"取消注释即恢复"不用再补一行；故 F401 是故意的。
from mcp.types import ToolAnnotations  # noqa: F401
from starlette.requests import Request
from starlette.responses import JSONResponse

from .api_client import ApiClient, ApiError, get_api_url

#: 返回给模型的正文上限。检索块本身可能很长，这里截断是为了守住上下文预算
#: （MCP 工具的返回值会长期留在对话里，堆积起来很容易吃掉 window）。
MAX_CONTENT_CHARS = 500

#: 服务标识。客户端（如 Open WebUI）展示工具时可能用到；真正决定工具前缀的是
#: 客户端连接配置里的 server id，不是这里。改名不影响功能。
SERVER_NAME = os.getenv("EMBEDDING_MCP_NAME", "vl-embedding")

mcp = FastMCP(
    SERVER_NAME,
    host=os.getenv("EMBEDDING_MCP_HOST", "0.0.0.0"),
    port=int(os.getenv("EMBEDDING_MCP_PORT", "8101")),
    stateless_http=True,
)

_api: ApiClient | None = None


def get_api_client() -> ApiClient:
    """获取进程内共享的 REST 客户端（懒加载）。"""
    global _api
    if _api is None:
        _api = ApiClient()
    return _api


def set_api_client(client: ApiClient | None) -> None:
    """替换/清空共享客户端（测试与自定义部署用）。"""
    global _api
    if _api is not None:
        _api.close()
    _api = client


def read_query_image(image_path: str) -> str:
    """把查询图片读成 base64（真正的解码在 REST 侧用 PIL 完成）。"""
    return base64.b64encode(Path(image_path).read_bytes()).decode()


@mcp.custom_route("/health", methods=["GET"])
async def health(_: Request) -> JSONResponse:
    """容器 healthcheck 探针（MCP 客户端不会调它）。

    **刻意只探本进程，不探上游 REST**：MCP 只是代理，REST 抖动不该让 MCP
    容器被反复重启（上游由 api 容器自己的健康检查负责）。返回体里带上目标
    地址，便于排查"指向了错的 REST"这类问题。
    """
    return JSONResponse(
        {
            "status": "ok",
            "server": SERVER_NAME,
            "api_url": _api.base_url if _api is not None else get_api_url(),
        }
    )


# --------------------------------------------------------------- add_file（暂停）
#
# 为什么关掉：MCP 的写操作意味着让 agent 自己决定往库里写什么，而这个链路
# 还没有经过可靠性验证（重复入库、并发写、错误的文件名/类型都会留下垃圾）。
# 入库请走 ``POST /api/admin/files``（SSE）或前端。
#
# 恢复方式：把下面这段的 ``@mcp.tool()`` 装饰器取消注释即可（实现已改为走 REST）。
#
# @mcp.tool()
# def add_file(
#     file_path: str,
#     collection: str = "default",
# ) -> dict[str, Any]:
#     """
#     添加文件到向量数据库，支持 PDF、DOCX、XLSX、MD、图片等格式。
#
#     Args:
#         file_path: 文件路径
#         collection: 集合名称
#
#     Returns:
#         添加结果，包含 file_id 和 node_count
#     """
#     path = Path(file_path)
#     if not path.exists():
#         return {
#             "success": False,
#             "error": f"文件不存在: {file_path}",
#             "message": f"文件不存在: {file_path}",
#         }
#
#     done = get_api_client().upload_file(
#         file_name=path.name,
#         content=path.read_bytes(),
#         collection=collection,
#     )
#     return {
#         "success": True,
#         "file_id": done.get("file_id"),
#         "node_count": done.get("node_count", 0),
#         "message": done.get("message", ""),
#     }


@mcp.tool(title="向量检索")
def query(
    text: str = "",
    image_path: str | None = None,
    image_base64: str | None = None,
    collection: str = "default",
    limit: int = 5,
    file_id: str | None = None,
    node_type: str | None = None,
    block_type: str | None = None,
    min_importance: float | None = None,
    enhanced: bool = False,
    min_score: float = 0.5,
) -> str:
    """向量相似度查询，支持文本与图片多模态查询。

    返回的每个结果里 ``image_uris`` 是**绝对 HTTP URL**：人可以直接点开看图，
    模型只读到一行 URL。这是因为 MCP 的图片内容块在各客户端上行为不一致，
    有的客户端会把 base64 当文本灌进模型上下文（各客户端行为的实测对照表在
    README「MCP Server」一节）。

    Args:
        text: 查询文本
        image_path: 查询图片路径。**注意这是本 MCP 服务所在机器的路径**——
            容器化部署时客户端机器上的路径在这里读不到，那种情况请改用
            ``image_base64``，或把图片放进挂载给本容器的共享目录
        image_base64: 查询图片的 base64（与 ``image_path`` 二选一即可）
        collection: 集合名称
        limit: 返回数量
        file_id: 过滤文件 ID
        node_type: 过滤节点类型 (text/table/image)
        block_type: 过滤块类型 (text/table/image/mixed)
        min_importance: 最小重要性分数
        enhanced: 是否启用检索增强（粗检索 + 按块类型/重要性重排 + 相邻块上下文）
        min_score: 检索增强的最小相似度阈值（enhanced=True 时生效）

    Returns:
        搜索结果 JSON
    """
    if not text and not image_path and not image_base64:
        return json.dumps(
            {
                "error": "请提供查询文本、image_path 或 image_base64",
                "results": [],
            },
            ensure_ascii=False,
        )

    api = get_api_client()
    if image_base64:
        encoded = image_base64
    elif image_path:
        try:
            encoded = read_query_image(image_path)
        except OSError as error:
            return json.dumps(
                {
                    "error": (
                        f"读取查询图片失败: {error}。"
                        "注意 image_path 是 MCP 服务端的路径；"
                        "容器部署请改用 image_base64，或把图片放进共享挂载目录"
                    ),
                    "results": [],
                },
                ensure_ascii=False,
            )
    else:
        encoded = None

    response = api.query(
        text=text or "",
        image_base64=encoded,
        collection=collection,
        limit=limit,
        file_id=file_id,
        node_type=node_type,
        block_type=block_type,
        min_importance=min_importance,
        enhanced=enhanced,
        min_score=min_score,
    )

    formatted_results: list[dict[str, Any]] = []
    for item in response.get("results", []):
        formatted: dict[str, Any] = {
            "score": item.get("score"),
            "content": (item.get("content") or "")[:MAX_CONTENT_CHARS],
            "node_id": item.get("node_id"),
            "file_id": item.get("file_id"),
            "file_name": item.get("file_name", ""),
            "node_type": item.get("node_type"),
            "block_type": item.get("block_type"),
            "breadcrumb": item.get("breadcrumb"),
            "block_index": item.get("block_index"),
            "total_blocks": item.get("total_blocks"),
            "importance_score": item.get("importance_score"),
            "image_count": item.get("image_count", 0),
            "image_uris": _absolute_image_uris(api, item, collection),
        }
        if enhanced:
            formatted["raw_score"] = item.get("raw_score")
            formatted["relevance_reason"] = item.get("relevance_reason", "")
            formatted["context_count"] = item.get("context_count", 0)
        formatted_results.append(formatted)

    payload: dict[str, Any] = {
        "total": len(formatted_results),
        "collection": collection,
        "enhanced": enhanced,
        "results": formatted_results,
    }
    if enhanced:
        payload["min_score"] = min_score

    return json.dumps(payload, ensure_ascii=False)


def _absolute_image_uris(
    api: ApiClient, item: dict[str, Any], collection: str
) -> list[str]:
    """把 REST 返回的图片路径补成绝对 URL。

    REST 侧刻意返回**相对路径**（前端可能挂在任意 origin 或反向代理后面，
    服务端不该替它决定绝对地址），补全这一步由客户端完成。
    """
    uris = item.get("image_uris") or []
    if uris:
        return [api.absolute(uri) for uri in uris]

    # 兜底：服务端没给 uris 时按 image_count 自己拼
    node_id = item.get("node_id")
    if not node_id:
        return []
    return [
        api.image_url(node_id, index, collection)
        for index in range(int(item.get("image_count") or 0))
    ]


@mcp.tool(title="集合信息")
def get_collection_info(collection: str = "default") -> dict[str, Any]:
    """获取集合信息（只读）。

    Args:
        collection: 集合名称

    Returns:
        集合节点数、文档库文档数、向量维度，以及本服务所连接的 REST 地址。
        注意 ``document_count`` 是**全局**计数——doc_store 不按集合分区。
    """
    api = get_api_client()
    info = api.collection_info(collection)
    return {
        "collection": info.get("collection", collection),
        "node_count": info.get("node_count", 0),
        "document_count": info.get("document_count", 0),
        "vector_size": info.get("vector_size"),
        "api_url": api.base_url,
    }


# ------------------------------------------------------- delete_file（未注册）
#
# 为什么关掉：本服务现在挂在 dataManager 的 ``mcp-server`` 后面（套壳），而那个 MCP 面是
# **只读**的 —— 它的 README 写明"不写数据（只有读工具）；写工具要等逐次调用审批的设计定稿"，
# 还专门拒绝把破坏性端点自动暴露出去。一个会删向量与原文的工具从挂载通道混进去，
# 与那边的边界直接冲突；而"删文件"本来也是人该拍的板（与去掉 clear_collection 同一判断）。
#
# 删除能力没有消失：``DELETE /api/admin/files/{file_id}``（向量 + 原文，完整绑定）与 web 界面照旧。
#
# 恢复方式：把下面 ``@mcp.tool(...)`` 整段取消注释即可。选择"只注释装饰器、保留函数体"，
# 是因为实现与它的 REST 调用都还在被单测直接调（``tests/test_mcp_proxy.py``），
# 这条链路不会因为没注册而烂掉。
#
# @mcp.tool(
#     title="删除文件",
#     annotations=ToolAnnotations(
#         destructiveHint=True,
#         idempotentHint=True,
#         openWorldHint=False,
#     ),
# )
def delete_file(file_id: str, collection: str = "default") -> dict[str, Any]:
    """删除一个文件：该文件在向量库中的全部节点与文档库中的原文一起删除。

    **本函数当前未注册为 MCP 工具**（原因见上方说明），保留它是为了将来能一行恢复。
    本服务对外的 MCP 面只剩 query / get_collection_info 两个只读工具。

    两者是完整绑定的，不存在只删一半的中间状态。文件不存在时返回错误。

    Args:
        file_id: 文件 ID（从 query 结果中获取）
        collection: 集合名称

    Returns:
        删除结果，包含 removed_count 与 removed_document
    """
    result = get_api_client().delete_file(file_id=file_id, collection=collection)
    return {
        "success": result.get("success", True),
        "removed_count": result.get("removed_count", 0),
        "removed_document": result.get("removed_document", False),
        "message": result.get("message", ""),
    }


__all__ = [
    "mcp",
    "get_api_client",
    "set_api_client",
    "read_query_image",
    "ApiError",
]
