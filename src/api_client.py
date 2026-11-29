"""REST API 客户端 —— MCP 服务与 CLI 共用的唯一数据通道。

架构约定（见 README「架构」一节）：

* **REST 服务（``web/backend``）是存储的唯一所有者与唯一写者。**
* MCP 服务与 CLI 不再自己打开 Qdrant / 文档库 / 模型，而是调用这里的方法走 HTTP。
  这样本地模式下「同一存储目录只允许一个 Qdrant client」的独占锁问题从根上消失。
* 也因此 MCP 进程不加载 onnx/torch，启动是毫秒级的。

环境变量：

* ``EMBEDDING_API_URL``    —— REST 服务地址，默认 ``http://127.0.0.1:8001``
* ``EMBEDDING_PUBLIC_URL`` —— 拼给「人」看的绝对 URL 用的对外地址（容器化后通常
  与 API_URL 不同：API_URL 是容器内怎么连，PUBLIC_URL 是浏览器怎么连）。
  默认取 ``EMBEDDING_API_URL``。
"""

from __future__ import annotations

import json
import mimetypes
import os
from typing import Any

import httpx

DEFAULT_API_URL = "http://127.0.0.1:8001"

#: 首次查询会触发服务端懒加载嵌入模型（十几秒），入库带图文档也可能很久，
#: 所以读超时必须放宽；连接超时则应该短，便于快速暴露「服务没起」。
CONNECT_TIMEOUT = 5.0
READ_TIMEOUT = 600.0
WRITE_TIMEOUT = 300.0


def get_api_url() -> str:
    """REST 服务地址（去掉尾部斜杠）。"""
    return os.getenv("EMBEDDING_API_URL", DEFAULT_API_URL).rstrip("/")


def get_public_url() -> str:
    """对外可访问的地址，用于拼接给人看的图片 URL。"""
    return os.getenv("EMBEDDING_PUBLIC_URL", "").rstrip("/") or get_api_url()


class ApiError(RuntimeError):
    """REST 调用失败：连不上、超时，或返回了非 2xx。

    Attributes:
        status_code: HTTP 状态码；连接层面的失败为 None
        detail: 服务端返回的 ``detail`` 字段（FastAPI 的错误体）
    """

    def __init__(
        self,
        message: str,
        status_code: int | None = None,
        detail: str | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.detail = detail


class ApiClient:
    """REST API 的薄封装。

    Args:
        base_url: REST 服务地址，默认取 ``EMBEDDING_API_URL``
        public_url: 对外地址，默认取 ``EMBEDDING_PUBLIC_URL``
        api_prefix: 路由前缀，与 ``web.backend.config.settings.api_prefix`` 一致
        timeout: 覆盖默认超时（测试用）
        transport: 覆盖 httpx 传输层（测试用 ``httpx.MockTransport``）

    Examples:
        >>> with ApiClient() as api:
        ...     api.health()["backend"]
        'gemma'
    """

    def __init__(
        self,
        base_url: str | None = None,
        public_url: str | None = None,
        api_prefix: str = "/api",
        timeout: httpx.Timeout | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.base_url = (base_url or get_api_url()).rstrip("/")
        self.public_url = (public_url or get_public_url()).rstrip("/")
        self.api_prefix = api_prefix
        self._client = httpx.Client(
            base_url=self.base_url,
            transport=transport,
            timeout=timeout
            or httpx.Timeout(
                READ_TIMEOUT,
                connect=CONNECT_TIMEOUT,
                write=WRITE_TIMEOUT,
                pool=CONNECT_TIMEOUT,
            ),
        )

    # ------------------------------------------------------------- 基础设施
    def __enter__(self) -> "ApiClient":
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def close(self) -> None:
        self._client.close()

    def _url(self, path: str) -> str:
        return f"{self.api_prefix}{path}"

    def _request(
        self,
        method: str,
        path: str,
        *,
        prefixed: bool = True,
        **kwargs: Any,
    ) -> httpx.Response:
        """发请求并把连接层面／HTTP 层面的失败统一成 :class:`ApiError`。

        Args:
            method: HTTP 方法
            path: 路由路径
            prefixed: 是否加上 ``api_prefix``。``/health`` 这类**应用级**路由
                不在 ``/api`` 之下，必须传 False。
        """
        url = self._url(path) if prefixed else path
        try:
            response = self._client.request(method, url, **kwargs)
        except httpx.TimeoutException as error:
            raise ApiError(
                f"请求 REST 服务超时（{self.base_url}{url}）：{error}"
            ) from error
        except httpx.HTTPError as error:
            raise ApiError(
                f"无法连接 REST 服务 {self.base_url}：{error}\n"
                "请先启动服务： .\\.venv\\Scripts\\python.exe -m web.backend.main"
            ) from error

        if response.status_code >= 400:
            raise ApiError(
                self._error_message(response),
                status_code=response.status_code,
                detail=self._error_detail(response),
            )
        return response

    @staticmethod
    def _error_detail(response: httpx.Response) -> str | None:
        try:
            body = response.json()
        except (json.JSONDecodeError, ValueError):
            return response.text or None
        if isinstance(body, dict):
            detail = body.get("detail")
            return detail if isinstance(detail, str) else json.dumps(
                detail, ensure_ascii=False
            )
        return None

    def _error_message(self, response: httpx.Response) -> str:
        detail = self._error_detail(response)
        suffix = f"：{detail}" if detail else ""
        return f"REST 返回 {response.status_code}{suffix}"

    # ---------------------------------------------------------------- 元信息
    def health(self) -> dict[str, Any]:
        """``GET /health``：后端名、向量维度、存储位置。

        注意这条路由挂在应用根上（``/health``），**不在** ``/api`` 前缀之下。
        """
        return self._request("GET", "/health", prefixed=False).json()

    def list_collections(self) -> list[str]:
        """``GET /admin/collections``：集合名列表。"""
        return list(
            self._request("GET", "/admin/collections").json().get("collections", [])
        )

    def collection_info(self, collection: str = "default") -> dict[str, Any]:
        """``GET /user/collections/{name}``：节点数/文档数/维度。"""
        return self._request("GET", f"/user/collections/{collection}").json()

    # ------------------------------------------------------------ 文件与入库
    def list_files(self, collection: str = "default") -> list[dict[str, Any]]:
        """``GET /admin/files``：文件列表（含各自的节点数）。"""
        return list(
            self._request(
                "GET", "/admin/files", params={"collection": collection}
            ).json().get("files", [])
        )

    def get_file(self, file_id: str, collection: str = "default") -> dict[str, Any]:
        """``GET /admin/files/{file_id}``：文件详情（含 Markdown 全文）。"""
        return self._request(
            "GET", f"/admin/files/{file_id}", params={"collection": collection}
        ).json()

    def upload_file(
        self,
        file_name: str,
        content: bytes,
        collection: str = "default",
    ) -> dict[str, Any]:
        """``POST /admin/files``：入库一个文件，返回 SSE 里的 ``done`` 事件。

        Raises:
            ApiError: 连不上、非 2xx，或 SSE 流里出现 ``stage=error``
        """
        mime = mimetypes.guess_type(file_name)[0] or "application/octet-stream"
        response = self._request(
            "POST",
            "/admin/files",
            files={"file": (file_name, content, mime)},
            data={"collection": collection},
        )

        events = parse_sse(response.text)
        for event in events:
            if event.get("stage") == "error":
                raise ApiError(f"入库失败：{event.get('message')}")
        done = [e for e in events if e.get("stage") == "done"]
        if not done:
            raise ApiError(f"入库未返回完成事件：{events}")
        return done[-1]

    # ---------------------------------------------------------------- 查询
    def query(
        self,
        text: str = "",
        image_base64: str | None = None,
        collection: str = "default",
        limit: int = 10,
        file_id: str | None = None,
        node_type: str | None = None,
        block_type: str | None = None,
        min_importance: float | None = None,
        enhanced: bool = False,
        min_score: float = 0.5,
    ) -> dict[str, Any]:
        """``POST /user/query``：向量检索（支持图文混合 / 元数据过滤 / 检索增强）。"""
        payload: dict[str, Any] = {
            "text": text,
            "collection": collection,
            "limit": limit,
            "enhanced": enhanced,
            "min_score": min_score,
        }
        for key, value in (
            ("image_base64", image_base64),
            ("file_id", file_id),
            ("node_type", node_type),
            ("block_type", block_type),
            ("min_importance", min_importance),
        ):
            if value is not None:
                payload[key] = value
        return self._request("POST", "/user/query", json=payload).json()

    def node_detail(self, node_id: str, collection: str = "default") -> dict[str, Any] | None:
        """``GET /user/nodes/{node_id}``：节点详情；节点不存在返回 None。"""
        try:
            return self._request(
                "GET", f"/user/nodes/{node_id}", params={"collection": collection}
            ).json()
        except ApiError as error:
            if error.status_code == 404:
                return None
            raise

    def image_bytes(
        self, node_id: str, image_index: int, collection: str = "default"
    ) -> tuple[bytes, str]:
        """``GET /user/nodes/{node_id}/images/{index}``：图片字节 + 真实 media_type。"""
        response = self._request(
            "GET",
            f"/user/nodes/{node_id}/images/{image_index}",
            params={"collection": collection},
        )
        return response.content, response.headers.get("content-type", "image/png")

    def image_url(self, node_id: str, image_index: int, collection: str = "default") -> str:
        """拼一个**绝对**的图片 URL（给人点开用的；图片为什么只能走 HTTP URL —— 见 README
        「MCP Server」一节）。"""
        return (
            f"{self.public_url}{self.api_prefix}/user/nodes/{node_id}"
            f"/images/{image_index}?collection={collection}"
        )

    def absolute(self, path: str) -> str:
        """把服务端返回的相对路径补成绝对 URL（已经是绝对地址则原样返回）。"""
        if path.startswith(("http://", "https://")):
            return path
        return f"{self.public_url}{path if path.startswith('/') else '/' + path}"

    # ---------------------------------------------------------------- 删除
    def delete_file(self, file_id: str, collection: str = "default") -> dict[str, Any]:
        """``DELETE /admin/files/{file_id}``：删该文件的向量与原文（完整绑定）。"""
        return self._request(
            "DELETE", f"/admin/files/{file_id}", params={"collection": collection}
        ).json()

    def delete_collection(self, name: str) -> dict[str, Any]:
        """``DELETE /admin/collections/{name}``：删集合及其全部文件的原文。"""
        return self._request("DELETE", f"/admin/collections/{name}").json()


def parse_sse(text: str) -> list[dict[str, Any]]:
    """解析 ``text/event-stream`` 响应体里的 ``data:`` 行。

    无法解析的行会被跳过（SSE 允许注释行与心跳）。
    """
    events: list[dict[str, Any]] = []
    for line in text.splitlines():
        if not line.startswith("data:"):
            continue
        try:
            events.append(json.loads(line[5:].strip()))
        except json.JSONDecodeError:
            continue
    return events
