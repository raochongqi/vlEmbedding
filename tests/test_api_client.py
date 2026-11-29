"""``src/api_client.py`` 的单元测试。

用 ``httpx.MockTransport`` 在进程内伪造 REST 响应，所以不需要起服务、不需要模型。
真实 HTTP 链路（MCP → REST → 存储）由 ``test_mcp_server.py`` 端到端覆盖。
"""

from __future__ import annotations

import json

import httpx
import pytest

from src.api_client import (
    ApiClient,
    ApiError,
    get_api_url,
    get_public_url,
    parse_sse,
)


def make_client(handler) -> ApiClient:
    """造一个把请求交给 ``handler`` 的客户端（不碰网络）。"""
    return ApiClient(
        base_url="http://rest.test:9999",
        public_url="http://public.test:8080",
        transport=httpx.MockTransport(handler),
    )


class TestEnvConfig:
    def test_defaults(self, monkeypatch):
        monkeypatch.delenv("EMBEDDING_API_URL", raising=False)
        monkeypatch.delenv("EMBEDDING_PUBLIC_URL", raising=False)
        assert get_api_url() == "http://127.0.0.1:8001"
        # PUBLIC_URL 留空时回落到 API_URL
        assert get_public_url() == get_api_url()

    def test_env_override_strips_trailing_slash(self, monkeypatch):
        monkeypatch.setenv("EMBEDDING_API_URL", "http://box:8001/")
        monkeypatch.setenv("EMBEDDING_PUBLIC_URL", "http://box.example.com/")
        assert get_api_url() == "http://box:8001"
        assert get_public_url() == "http://box.example.com"


class TestParseSse:
    def test_parses_data_lines(self):
        body = (
            'data: {"stage": "processing", "progress": 0}\n\n'
            'data: {"stage": "done", "file_id": "f1", "node_count": 3}\n\n'
        )
        events = parse_sse(body)
        assert [e["stage"] for e in events] == ["processing", "done"]

    def test_ignores_comments_and_bad_json(self):
        body = ": keep-alive\ndata: not-json\n\n" 'data: {"stage": "done"}\n\n'
        assert parse_sse(body) == [{"stage": "done"}]

    def test_empty_body(self):
        assert parse_sse("") == []


class TestUrlBuilding:
    def test_image_url_is_absolute_and_queryable(self):
        api = make_client(lambda request: httpx.Response(200))
        url = api.image_url("n1", 2, "mycol")
        assert url == "http://public.test:8080/api/user/nodes/n1/images/2?collection=mycol"
        api.close()

    def test_absolute_keeps_absolute_and_prefixes_relative(self):
        api = make_client(lambda request: httpx.Response(200))
        assert api.absolute("http://x/y") == "http://x/y"
        assert api.absolute("/api/user/nodes/n1/images/0") == (
            "http://public.test:8080/api/user/nodes/n1/images/0"
        )
        assert api.absolute("api/user/x") == "http://public.test:8080/api/user/x"
        api.close()


class TestErrorMapping:
    def test_health_is_not_under_api_prefix(self):
        """/health 挂在应用根上，不能被加上 /api 前缀（曾因此 404）。"""
        seen: dict = {}

        def handler(request: httpx.Request) -> httpx.Response:
            seen["path"] = request.url.path
            return httpx.Response(200, json={"status": "ok"})

        api = make_client(handler)
        assert api.health() == {"status": "ok"}
        assert seen["path"] == "/health"
        api.close()

    def test_http_error_carries_status_and_detail(self):
        api = make_client(
            lambda request: httpx.Response(404, json={"detail": "未找到文件: abc"})
        )
        with pytest.raises(ApiError) as excinfo:
            api.delete_file("abc")
        assert excinfo.value.status_code == 404
        assert excinfo.value.detail == "未找到文件: abc"
        assert "未找到文件: abc" in str(excinfo.value)
        api.close()

    def test_connection_failure_gives_actionable_message(self):
        def handler(request):
            raise httpx.ConnectError("connection refused", request=request)

        api = make_client(handler)
        with pytest.raises(ApiError) as excinfo:
            api.health()
        message = str(excinfo.value)
        assert "无法连接 REST 服务 http://rest.test:9999" in message
        assert "web.backend.main" in message, "应提示怎么启动服务"
        assert excinfo.value.status_code is None
        api.close()

    def test_timeout_is_reported_separately(self):
        def handler(request):
            raise httpx.ReadTimeout("too slow", request=request)

        api = make_client(handler)
        with pytest.raises(ApiError) as excinfo:
            api.health()
        assert "超时" in str(excinfo.value)
        api.close()

    def test_node_detail_returns_none_on_404(self):
        api = make_client(lambda request: httpx.Response(404, json={"detail": "no"}))
        assert api.node_detail("nope") is None
        api.close()

    def test_node_detail_reraises_other_errors(self):
        api = make_client(lambda request: httpx.Response(500, json={"detail": "boom"}))
        with pytest.raises(ApiError):
            api.node_detail("x")
        api.close()


class TestUploadFile:
    def test_returns_done_event(self):
        def handler(request: httpx.Request) -> httpx.Response:
            assert request.url.path == "/api/admin/files"
            body = request.read().decode("utf-8", "replace")
            assert "mcp_e2e_fixture.md" in body
            return httpx.Response(
                200,
                headers={"content-type": "text/event-stream"},
                text=(
                    'data: {"stage": "processing", "progress": 0}\n\n'
                    'data: {"stage": "done", "file_id": "f1", "node_count": 7}\n\n'
                ),
            )

        api = make_client(handler)
        done = api.upload_file("mcp_e2e_fixture.md", b"# hi", "mcp_e2e")
        assert done["file_id"] == "f1"
        assert done["node_count"] == 7
        api.close()

    def test_error_event_becomes_api_error(self):
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                text='data: {"stage": "error", "message": "文件解析失败: 坏PDF"}\n\n',
            )

        api = make_client(handler)
        with pytest.raises(ApiError) as excinfo:
            api.upload_file("bad.pdf", b"%PDF", "default")
        assert "文件解析失败: 坏PDF" in str(excinfo.value)
        api.close()

    def test_missing_done_event_becomes_api_error(self):
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, text=": only a comment\n\n")

        api = make_client(handler)
        with pytest.raises(ApiError) as excinfo:
            api.upload_file("x.md", b"x", "default")
        assert "未返回完成事件" in str(excinfo.value)
        api.close()


class TestQueryPayload:
    def test_omits_none_filters_and_keeps_defaults(self):
        captured: dict = {}

        def handler(request: httpx.Request) -> httpx.Response:
            captured.update(json.loads(request.read()))
            return httpx.Response(200, json={"success": True, "total": 0, "results": []})

        api = make_client(handler)
        api.query(text="hi", collection="c1", limit=3)
        assert captured == {
            "text": "hi",
            "collection": "c1",
            "limit": 3,
            "enhanced": False,
            "min_score": 0.5,
        }
        api.close()

    def test_includes_filters_when_given(self):
        captured: dict = {}

        def handler(request: httpx.Request) -> httpx.Response:
            captured.update(json.loads(request.read()))
            return httpx.Response(200, json={"success": True, "total": 0, "results": []})

        api = make_client(handler)
        api.query(
            text="hi",
            image_base64="AAAA",
            file_id="f1",
            node_type="text",
            block_type="table",
            min_importance=0.5,
            enhanced=True,
            min_score=0.0,
        )
        assert captured["image_base64"] == "AAAA"
        assert captured["file_id"] == "f1"
        assert captured["node_type"] == "text"
        assert captured["block_type"] == "table"
        assert captured["min_importance"] == 0.5
        assert captured["enhanced"] is True
        assert captured["min_score"] == 0.0
        api.close()


class TestDeleteRoutes:
    def test_delete_file_hits_bound_endpoint(self):
        seen: dict = {}

        def handler(request: httpx.Request) -> httpx.Response:
            seen["method"] = request.method
            seen["path"] = request.url.path
            seen["query"] = dict(request.url.params)
            return httpx.Response(
                200,
                json={
                    "success": True,
                    "removed_count": 5,
                    "removed_document": True,
                    "message": "ok",
                },
            )

        api = make_client(handler)
        result = api.delete_file("f1", "c2")
        assert seen == {
            "method": "DELETE",
            "path": "/api/admin/files/f1",
            "query": {"collection": "c2"},
        }
        assert result["removed_count"] == 5
        api.close()

    def test_delete_collection_hits_bound_endpoint(self):
        seen: dict = {}

        def handler(request: httpx.Request) -> httpx.Response:
            seen["method"] = request.method
            seen["path"] = request.url.path
            return httpx.Response(
                200,
                json={
                    "success": True,
                    "collection": "c1",
                    "dropped": True,
                    "removed_nodes": 3,
                    "removed_documents": 1,
                    "message": "ok",
                },
            )

        api = make_client(handler)
        result = api.delete_collection("c1")
        assert seen == {"method": "DELETE", "path": "/api/admin/collections/c1"}
        assert result["removed_documents"] == 1
        api.close()


class TestImageBytes:
    def test_returns_bytes_and_media_type(self):
        def handler(request: httpx.Request) -> httpx.Response:
            assert request.url.path == "/api/user/nodes/n1/images/0"
            return httpx.Response(
                200, content=b"\x89PNG\r\n\x1a\n", headers={"content-type": "image/png"}
            )

        api = make_client(handler)
        data, media_type = api.image_bytes("n1", 0, "c1")
        assert data.startswith(b"\x89PNG")
        assert media_type == "image/png"
        api.close()
