"""REST API 测试（web/backend）。

用 FastAPI TestClient 走完整生命周期（含 lifespan），并复用真实的
``AppContext``、文档处理器与 gemma 后端，因此这是端到端测试而非 mock。

模型目录不存在时整组跳过。
"""

from __future__ import annotations

import base64
import io
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image as PILImage

MODEL_DIR = Path("models/gemmaEmbedding")


def _model_available() -> bool:
    return (MODEL_DIR / "onnx" / "model_quantized.onnx").is_file()


pytestmark = pytest.mark.skipif(
    not _model_available(), reason=f"{MODEL_DIR} 不存在"
)

PNG_DATA_URI_HEAD = "data:image/png;base64,"


def _png_base64() -> str:
    buf = io.BytesIO()
    PILImage.new("RGB", (48, 32), (10, 90, 180)).save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode()


def _fixture_markdown() -> bytes:
    return f"""# 服务手册

## 概述

项目代号 **Zephyr-77**，部署区域为华东三区，入口限流按令牌桶实现。

## 架构图

![架构示意图]({PNG_DATA_URI_HEAD}{_png_base64()})

## 容量水位

容量水位以 CPU 与内存的长期分位数为准，超过警戒线需要提前扩容。
""".encode("utf-8")


@pytest.fixture
def client(tmp_path, monkeypatch):
    """隔离的 TestClient。

    ``AppContext`` 是全局单例，所以这里显式重置它并灌入临时路径，
    否则会用到 ./data 并与其他测试互相干扰。
    """
    monkeypatch.setenv("EMBEDDING_BACKEND", "gemma")
    monkeypatch.delenv("EMBEDDING_QDRANT_URL", raising=False)

    from src import app_context

    app_context.reset_app_context()
    app_context.init_app_context(
        qdrant_path=str(tmp_path / "qdrant"),
        qdrant_url=None,
        doc_store_path=str(tmp_path / "docs.db"),
    )

    from web.backend.main import app

    with TestClient(app) as test_client:
        yield test_client

    app_context.reset_app_context()


def _upload(client: TestClient, name: str, content: bytes, collection: str = "default"):
    """上传并解析 SSE 事件序列。"""
    response = client.post(
        "/api/admin/files",
        files={"file": (name, content, "text/markdown")},
        data={"collection": collection},
    )
    events = []
    for line in response.text.splitlines():
        if line.startswith("data:"):
            events.append(json.loads(line[5:].strip()))
    return response, events


def _ingest(client: TestClient, collection: str = "default") -> dict:
    """入库一篇带图的文档，返回 done 事件。"""
    response, events = _upload(client, "manual.md", _fixture_markdown(), collection)
    assert response.status_code == 200
    done = [e for e in events if e.get("stage") == "done"]
    assert done, f"未收到 done 事件: {events}"
    return done[0]


class TestMeta:
    def test_meta(self, client):
        """元信息在 ``/meta``——``/`` 已经让给页面（见 tests/test_static_page.py）。"""
        body = client.get("/meta").json()
        assert body["name"] == "Embedding Web UI"
        assert body["version"] == "0.1.0"
        assert body["docs"] == "/docs"

    def test_health_reports_backend_and_dim(self, client):
        body = client.get("/health").json()
        assert body["status"] == "ok"
        assert body["backend"] == "gemma"
        assert body["vector_size"] == 512
        assert body["api_prefix"] == "/api"

    def test_openapi_schema_available(self, client):
        schema = client.get("/openapi.json").json()
        assert "/api/user/query" in schema["paths"]
        assert "/api/admin/files/{file_id}" in schema["paths"]
        assert "/api/admin/collections/{name}" in schema["paths"]

    def test_delete_surface_is_only_two_routes(self, client):
        """删除面收敛为 2 条：删文件、删集合（见 README「REST API」一节）。"""
        paths = client.get("/openapi.json").json()["paths"]
        deletes = {
            path
            for path, methods in paths.items()
            if "delete" in methods
        }
        assert deletes == {
            "/api/admin/files/{file_id}",
            "/api/admin/collections/{name}",
        }


class TestUploadAndFiles:
    def test_upload_returns_sse_done_with_file_id(self, client):
        response, events = _upload(client, "manual.md", _fixture_markdown())
        assert response.status_code == 200
        assert events[0]["stage"] == "processing"
        done = [e for e in events if e["stage"] == "done"][0]
        assert done["file_id"]
        assert done["node_count"] >= 3
        assert done["file_name"] == "manual.md"

    def test_upload_rejects_unsupported_type(self, client):
        response = client.post(
            "/api/admin/files",
            files={"file": ("bad.exe", b"MZ", "application/octet-stream")},
        )
        assert response.status_code == 400
        assert "不支持的文件类型" in response.json()["detail"]

    def test_list_files_reports_node_count(self, client):
        done = _ingest(client)
        body = client.get("/api/admin/files").json()
        assert body["success"] is True
        entry = [f for f in body["files"] if f["file_id"] == done["file_id"]][0]
        assert entry["file_name"] == "manual.md"
        assert entry["node_count"] == done["node_count"]

    def test_file_detail_includes_content(self, client):
        done = _ingest(client)
        body = client.get(f"/api/admin/files/{done['file_id']}").json()
        assert body["file_name"] == "manual.md"
        assert "Zephyr-77" in body["content"]

    def test_file_detail_missing_returns_404(self, client):
        assert client.get("/api/admin/files/nope").status_code == 404


class TestNoPhantomCollections:
    """读接口不应有"顺手建集合"的副作用（见 README「REST API」的「读接口不会创建集合」）。

    集合名拼错一个字母曾经会在 `meta.json` 里留下一个幽灵空集合，
    而调用方看到的是"没有结果"——两者都很难排查。
    """

    def test_list_files_on_missing_collection_does_not_create_it(self, client):
        response = client.get("/api/admin/files", params={"collection": "ghost"})
        assert response.status_code == 200
        assert response.json()["total"] == 0
        assert "ghost" not in client.get("/api/admin/collections").json()["collections"]

    def test_collection_info_on_missing_collection_returns_404(self, client):
        response = client.get("/api/user/collections/ghost")
        assert response.status_code == 404
        assert "未找到集合" in response.json()["detail"]
        assert "ghost" not in client.get("/api/admin/collections").json()["collections"]

    def test_query_on_missing_collection_returns_404_not_empty_results(self, client):
        response = client.post(
            "/api/user/query", json={"text": "任意", "collection": "ghost"}
        )
        assert response.status_code == 404
        assert "未找到集合" in response.json()["detail"]
        assert "ghost" not in client.get("/api/admin/collections").json()["collections"]

    def test_node_endpoints_on_missing_collection_return_404(self, client):
        assert client.get("/api/user/nodes/x", params={"collection": "ghost"}).status_code == 404
        assert (
            client.get(
                "/api/user/nodes/x/images/0", params={"collection": "ghost"}
            ).status_code
            == 404
        )
        assert "ghost" not in client.get("/api/admin/collections").json()["collections"]

    def test_upload_is_still_allowed_to_create_collection(self, client):
        """写入路径创建集合是正确行为，别一起改坏了。"""
        done = _ingest(client, collection="fresh")
        assert "fresh" in client.get("/api/admin/collections").json()["collections"]
        assert client.get("/api/user/collections/fresh").json()["node_count"] == done["node_count"]

    def test_delete_file_cleans_documents(self, client):
        done = _ingest(client)
        assert client.get("/api/admin/files").json()["total"] == 1

        response = client.delete(f"/api/admin/files/{done['file_id']}")
        assert response.status_code == 200
        body = response.json()
        assert body["removed_count"] == done["node_count"]
        assert body["removed_document"] is True

        # 文档库也要干净（这正是 DELETE /files 的语义：向量与原文完整绑定）
        assert client.get("/api/admin/files").json()["total"] == 0
        assert client.get("/api/user/collections/default").json()["node_count"] == 0

    def test_delete_file_missing_returns_404(self, client):
        """什么都没删掉的删除请求必须可见地失败，而不是回一句 success。"""
        assert client.delete("/api/admin/files/does-not-exist").status_code == 404

    def test_delete_file_is_idempotent_after_success(self, client):
        done = _ingest(client)
        assert client.delete(f"/api/admin/files/{done['file_id']}").status_code == 200
        # 第二次已经没有东西可删了
        assert client.delete(f"/api/admin/files/{done['file_id']}").status_code == 404


class TestQuery:
    def test_text_query(self, client):
        _ingest(client)
        body = client.post(
            "/api/user/query", json={"text": "华东三区 部署", "limit": 5}
        ).json()
        assert body["success"] is True
        assert body["enhanced"] is False
        assert body["total"] > 0
        top = body["results"][0]
        assert top["file_name"] == "manual.md"
        assert "Zephyr-77" in top["content"] or "华东三区" in top["content"]

    def test_enhanced_query_returns_extra_fields(self, client):
        _ingest(client)
        body = client.post(
            "/api/user/query",
            json={"text": "架构图", "limit": 3, "enhanced": True, "min_score": 0.0},
        ).json()
        assert body["enhanced"] is True
        assert body["total"] > 0
        top = body["results"][0]
        assert top["raw_score"] is not None
        assert top["relevance_reason"]
        assert "context_count" in top

    def test_enhanced_query_without_text_returns_400(self, client):
        _ingest(client)
        response = client.post("/api/user/query", json={"enhanced": True})
        assert response.status_code == 400

    def test_image_query_via_base64(self, client):
        _ingest(client)
        body = client.post(
            "/api/user/query",
            json={"text": "", "image_base64": _png_base64(), "limit": 3},
        ).json()
        assert body["total"] > 0
        assert any(r["image_count"] > 0 for r in body["results"])

    def test_bad_base64_returns_400(self, client):
        # 先入库，否则会先撞上"集合不存在 → 404"，测不到 base64 校验
        _ingest(client)
        response = client.post(
            "/api/user/query", json={"text": "x", "image_base64": "!!!not base64!!!"}
        )
        assert response.status_code == 400

    def test_metadata_only_query_without_filter_returns_400(self, client):
        """既无文本也无过滤条件时，vector_store 会抛 ValueError -> 400。"""
        _ingest(client)
        response = client.post("/api/user/query", json={"limit": 5})
        assert response.status_code == 400

    def test_metadata_query_with_filter(self, client):
        _ingest(client)
        body = client.post(
            "/api/user/query", json={"limit": 20, "node_type": "text"}
        ).json()
        assert body["total"] > 0
        assert all(r["node_type"] == "text" for r in body["results"])


class TestNodesAndImages:
    def test_node_detail(self, client):
        _ingest(client)
        node_id = client.post(
            "/api/user/query", json={"text": "架构图", "limit": 1}
        ).json()["results"][0]["node_id"]

        body = client.get(f"/api/user/nodes/{node_id}").json()
        assert body["node_id"] == node_id
        assert body["file_name"] == "manual.md"

    def test_node_detail_missing_returns_404(self, client):
        assert client.get("/api/user/nodes/nope").status_code == 404

    def test_image_endpoint_returns_png(self, client):
        _ingest(client)
        results = client.post(
            "/api/user/query", json={"text": "架构图", "limit": 10}
        ).json()["results"]
        with_image = [r for r in results if r["image_count"] > 0]
        assert with_image, "应检索到含图节点"
        node_id = with_image[0]["node_id"]

        response = client.get(f"/api/user/nodes/{node_id}/images/0")
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("image/")
        assert response.content[:8] == b"\x89PNG\r\n\x1a\n"

    def test_image_index_out_of_range_returns_400(self, client):
        _ingest(client)
        results = client.post(
            "/api/user/query", json={"text": "架构图", "limit": 10}
        ).json()["results"]
        node_id = [r for r in results if r["image_count"] > 0][0]["node_id"]
        assert client.get(f"/api/user/nodes/{node_id}/images/99").status_code == 400

    def test_image_on_text_node_returns_404(self, client):
        _ingest(client)
        results = client.post(
            "/api/user/query", json={"text": "容量水位", "limit": 10}
        ).json()["results"]
        text_node = [r for r in results if r["image_count"] == 0][0]["node_id"]
        assert client.get(f"/api/user/nodes/{text_node}/images/0").status_code == 404


class TestCollections:
    def test_list_collections(self, client):
        _ingest(client)
        body = client.get("/api/admin/collections").json()
        assert body["success"] is True
        assert "default" in body["collections"]

    def test_collection_info_reports_vector_size(self, client):
        done = _ingest(client)
        body = client.get("/api/user/collections/default").json()
        assert body["collection"] == "default"
        assert body["node_count"] == done["node_count"]
        assert body["document_count"] == 1
        assert body["vector_size"] == 512

    def test_delete_collection_removes_nodes_and_documents(self, client):
        """删集合 = 向量 + 集合配置 + 该集合的原文，一次到位（完整绑定）。"""
        done = _ingest(client)

        response = client.delete("/api/admin/collections/default")
        assert response.status_code == 200
        body = response.json()
        assert body["dropped"] is True
        assert body["removed_nodes"] == done["node_count"]
        assert body["removed_documents"] == 1

        assert "default" not in client.get("/api/admin/collections").json()["collections"]
        assert client.get("/api/admin/files").json()["total"] == 0

    def test_delete_collection_is_recreatable(self, client):
        """删干净之后同名重建不会读到旧数据（storage.sqlite 的坑）。"""
        _ingest(client)
        client.delete("/api/admin/collections/default")

        done = _ingest(client)
        info = client.get("/api/user/collections/default").json()
        assert info["node_count"] == done["node_count"]
        assert client.get("/api/admin/files").json()["total"] == 1

    def test_delete_collection_missing_returns_404(self, client):
        assert client.delete("/api/admin/collections/nope").status_code == 404

    def test_delete_collection_only_purges_its_own_documents(self, client):
        """原文是按 file_id 精确清理的，不能波及别的集合。"""
        alpha = _ingest(client, collection="alpha")
        beta = _ingest(client, collection="beta")
        assert client.get("/api/admin/files").json()["total"] == 2

        client.delete("/api/admin/collections/alpha")

        remaining = client.get("/api/admin/files").json()
        assert remaining["total"] == 1, "只应删掉 alpha 的原文"
        assert remaining["files"][0]["file_id"] == beta["file_id"]
        assert (
            client.get("/api/user/collections/beta").json()["node_count"]
            == beta["node_count"]
        )
        assert (
            client.get("/api/user/collections/beta").json()["document_count"] == 1
        )
        assert alpha["file_id"] != beta["file_id"]
