"""MCP 服务（纯 REST 代理）的单元测试。

不需要起服务：这里直接调用工具函数，并给它注入一个用
``httpx.MockTransport`` 伪装的 REST 后端。

这里是**契约测试**——工具清单、注解、以及「图片走 HTTP URL 而不是图片内容块」
这几个决定是图片通道结论的核心（见 README「MCP Server」），改坏了必须立刻红。
"""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest

import src.mcp_server as mcp_server
from src.api_client import ApiClient

EXPECTED_TOOLS = {"query", "get_collection_info"}


@pytest.fixture
def api(monkeypatch):
    """注入一个假的 REST 后端，测完还原全局客户端。"""

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/api/user/query":
            return httpx.Response(
                200,
                json={
                    "success": True,
                    "total": 1,
                    "enhanced": True,
                    "results": [
                        {
                            "score": 0.81,
                            "raw_score": 0.72,
                            "content": "架构示意图",
                            "node_id": "n1",
                            "file_id": "f1",
                            "file_name": "manual.md",
                            "node_type": "text",
                            "block_type": "mixed",
                            "breadcrumb": "架构图",
                            "block_index": 2,
                            "total_blocks": 4,
                            "importance_score": 1.0,
                            "image_count": 2,
                            "relevance_reason": "块类型加权",
                            "context_count": 1,
                            "image_uris": [
                                "/api/user/nodes/n1/images/0?collection=default",
                                "/api/user/nodes/n1/images/1?collection=default",
                            ],
                        }
                    ],
                },
            )
        if path == "/api/user/collections/default":
            return httpx.Response(
                200,
                json={
                    "collection": "default",
                    "node_count": 91,
                    "document_count": 10,
                    "vector_size": 512,
                    "qdrant_url": "./data/qdrant",
                },
            )
        if path == "/api/admin/files/f1":
            return httpx.Response(
                200,
                json={
                    "success": True,
                    "removed_count": 4,
                    "removed_document": True,
                    "message": "已删除 4 个节点及文档原文",
                },
            )
        if path == "/api/admin/files/missing":
            return httpx.Response(404, json={"detail": "未找到文件: missing"})
        raise AssertionError(f"未预期的请求: {request.method} {path}")

    client = ApiClient(
        base_url="http://rest.test:9999",
        public_url="http://public.test:8080",
        transport=httpx.MockTransport(handler),
    )
    mcp_server.set_api_client(client)
    yield client
    mcp_server.set_api_client(None)


def list_registered_tools() -> set[str]:
    tools = asyncio.run(mcp_server.mcp.list_tools())
    return {tool.name for tool in tools}


class TestRegistry:
    def test_exactly_two_read_only_tools(self):
        assert list_registered_tools() == EXPECTED_TOOLS

    def test_dangerous_and_unverified_tools_are_not_exposed(self):
        registered = list_registered_tools()
        for name in (
            "delete_file",  # 已撤出 AI 面：挂载到 dataManager 的只读 MCP 面
            "add_file",  # 写入可靠性未验证
            "clear_collection",  # 一次抹掉整库
            "get_node_image",  # 图片通道已移除
            "remove_by_node_ids",
            "remove_by_file_id",
        ):
            assert name not in registered

    def test_no_image_resources(self):
        """图片通道整体下线：资源也被移除（OWUI 会丢弃 blob）。"""
        templates = asyncio.run(mcp_server.mcp.list_resource_templates())
        assert templates == []

    def test_delete_file_kept_but_unregistered(self):
        """delete_file 只是"没接"：实现仍在，便于哪天客户要就给回去。"""
        assert "delete_file" not in list_registered_tools()
        assert callable(mcp_server.delete_file)


class TestQueryTool:
    def test_shapes_results_and_absolutizes_image_urls(self, api):
        payload = json.loads(mcp_server.query(text="架构图", collection="default"))

        assert payload["total"] == 1
        assert payload["enhanced"] is False
        item = payload["results"][0]
        assert item["node_id"] == "n1"
        assert item["image_count"] == 2
        assert item["image_uris"] == [
            "http://public.test:8080/api/user/nodes/n1/images/0?collection=default",
            "http://public.test:8080/api/user/nodes/n1/images/1?collection=default",
        ]
        # 非增强模式下不该出现增强字段
        assert "raw_score" not in item

    def test_enhanced_keeps_extra_fields(self, api):
        payload = json.loads(
            mcp_server.query(text="架构图", enhanced=True, min_score=0.0, limit=3)
        )
        assert payload["enhanced"] is True
        assert payload["min_score"] == 0.0
        item = payload["results"][0]
        assert item["raw_score"] == 0.72
        assert item["relevance_reason"] == "块类型加权"
        assert item["context_count"] == 1

    def test_content_is_truncated_for_context_budget(self, api):
        long_text = "长" * 1200

        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                json={
                    "success": True,
                    "total": 1,
                    "results": [{"node_id": "n", "content": long_text}],
                },
            )

        api._client = httpx.Client(
            base_url="http://rest.test:9999", transport=httpx.MockTransport(handler)
        )
        payload = json.loads(mcp_server.query(text="x"))
        assert len(payload["results"][0]["content"]) == mcp_server.MAX_CONTENT_CHARS

    def test_no_input_returns_error_json_without_calling_rest(self):
        payload = json.loads(mcp_server.query())
        assert payload["results"] == []
        assert "image_base64" in payload["error"]

    def test_image_base64_is_forwarded_to_rest(self, api):
        """容器场景不能靠 image_path（那是 MCP 服务端的路径），所以要有 base64 通道。"""
        seen: dict = {}

        def handler(request: httpx.Request) -> httpx.Response:
            seen.update(json.loads(request.read()))
            return httpx.Response(
                200, json={"success": True, "total": 0, "results": []}
            )

        api._client = httpx.Client(
            base_url="http://rest.test:9999", transport=httpx.MockTransport(handler)
        )
        mcp_server.query(text="", image_base64="QUJD")
        assert seen["image_base64"] == "QUJD"

    def test_missing_image_path_returns_actionable_error(self, api):
        """读不到文件时给中文提示并指向 image_base64，而不是抛异常。"""
        payload = json.loads(
            mcp_server.query(image_path="/nonexistent/nope.png")
        )
        assert payload["results"] == []
        assert "读取查询图片失败" in payload["error"]
        assert "image_base64" in payload["error"]

    def test_falls_back_to_constructed_urls_when_server_omits_them(self, api):
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                json={
                    "success": True,
                    "total": 1,
                    "results": [{"node_id": "n9", "image_count": 1}],
                },
            )

        api._client = httpx.Client(
            base_url="http://rest.test:9999", transport=httpx.MockTransport(handler)
        )
        payload = json.loads(mcp_server.query(text="x"))
        assert payload["results"][0]["image_uris"] == [
            "http://public.test:8080/api/user/nodes/n9/images/0?collection=default"
        ]


class TestOtherTools:
    def test_collection_info_reports_api_url(self, api):
        info = mcp_server.get_collection_info("default")
        assert info["node_count"] == 91
        assert info["document_count"] == 10
        assert info["vector_size"] == 512
        assert info["api_url"] == "http://rest.test:9999"

    def test_delete_file_reports_binding(self, api):
        result = mcp_server.delete_file("f1", "default")
        assert result["success"] is True
        assert result["removed_count"] == 4
        assert result["removed_document"] is True

    def test_delete_file_missing_propagates_api_error(self, api):
        from src.api_client import ApiError

        with pytest.raises(ApiError) as excinfo:
            mcp_server.delete_file("missing", "default")
        assert excinfo.value.status_code == 404

    def test_unreachable_rest_is_reported_not_fallen_back(self, monkeypatch):
        """REST 不可达时必须报错，不能悄悄回落成本地直连。"""
        from src.api_client import ApiError

        def handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("refused", request=request)

        mcp_server.set_api_client(
            ApiClient(
                base_url="http://rest.test:9999",
                transport=httpx.MockTransport(handler),
            )
        )
        try:
            with pytest.raises(ApiError):
                mcp_server.get_collection_info("default")
        finally:
            mcp_server.set_api_client(None)


class TestNoStorageAccess:
    def test_module_does_not_import_storage_or_model_stack(self):
        """代理进程不碰存储与模型——这正是独占锁冲突消失的原因。"""
        source = (
            __import__("pathlib").Path(mcp_server.__file__).read_text(encoding="utf-8")
        )
        code_lines = [
            line
            for line in source.splitlines()
            if line.strip() and not line.strip().startswith("#")
        ]
        # 注释里可以提，实际 import 里不行
        imports = [line for line in code_lines if line.startswith(("import ", "from "))]
        joined = "\n".join(imports)
        for forbidden in (
            "QdrantClient",
            "MarkdownDocumentStore",
            "DocumentProcessor",
            "Embedder",
            "onnxruntime",
        ):
            assert forbidden not in joined, f"MCP 代理不应依赖 {forbidden}"
