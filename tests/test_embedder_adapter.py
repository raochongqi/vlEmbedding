"""适配层测试：后端配置、上下文增强、图片解码、向量维度校验。

大部分用例不加载模型；仅最后一组会真正载入 EmbeddingGemma 2 的 ONNX 模型。

运行::

    python -m pytest tests/test_embedder_adapter.py -v
"""

from __future__ import annotations

import base64
import io
from pathlib import Path

import pytest
from PIL import Image

from src.config import get_backend
from src.db.doc_store import MarkdownDocumentStore
from src.md_ast.nodes import ImageNode, NodeLocation, ParagraphNode, TableNode, TextNode
from src.vector_store_v2 import VectorStoreV2

MODEL_DIR = "models/gemmaEmbedding"


def _png_data_uri(color: tuple[int, int, int] = (200, 40, 40)) -> str:
    image = Image.new("RGB", (64, 48), color)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")


def _leaf_under(*titles: str, content: str = "正文内容", **kwargs) -> TextNode:
    """构造一个挂在标题链下的文本叶子节点。

    真实解析器会在最外层加一个空标题的根节点，而 ``breadcrumb`` 不包含根节点，
    因此这里先造一个空根，保证面包屑与真实解析结果一致。
    """
    root = ParagraphNode(title="", level=0)
    current = root
    for level, title in enumerate(titles, start=1):
        child = ParagraphNode(title=title, level=level)
        current.add_child(child)
        current = child
    leaf = TextNode(content=content, **kwargs)
    current.add_child(leaf)
    return leaf


# ------------------------------------------------------------------ 后端配置
def test_default_backend_is_gemma_with_512_dims(monkeypatch):
    monkeypatch.delenv("EMBEDDING_BACKEND", raising=False)
    monkeypatch.delenv("EMBEDDING_TRUNCATE_DIM", raising=False)
    config = get_backend()
    assert config.name == "gemma"
    assert config.dim == 512
    assert config.truncate_dim == 512


def test_qwen_removed_entirely(monkeypatch):
    """qwen 后端已整体移除：显式选它会明确报错，而不是静默回落。"""
    monkeypatch.setenv("EMBEDDING_BACKEND", "qwen")
    with pytest.raises(ValueError, match="未知的"):
        get_backend()


def test_gemma_backend_defaults_to_512_dims(monkeypatch):
    """gemma 默认 MRL 截断到 512（原生 768）。"""
    monkeypatch.setenv("EMBEDDING_BACKEND", "gemma")
    monkeypatch.delenv("EMBEDDING_TRUNCATE_DIM", raising=False)
    config = get_backend()
    assert config.name == "gemma"
    assert config.native_dim == 768
    assert config.truncate_dim == 512
    assert config.dim == 512
    assert config.model_path == "models/gemmaEmbedding"

    monkeypatch.setenv("EMBEDDING_TRUNCATE_DIM", "256")
    assert get_backend().dim == 256
    assert get_backend().truncate_dim == 256

    # 768 视为不截断，且维度必须真的是 768（而不是回落到默认的 512）
    monkeypatch.setenv("EMBEDDING_TRUNCATE_DIM", "768")
    config = get_backend()
    assert config.truncate_dim is None
    assert config.dim == 768

    monkeypatch.setenv("EMBEDDING_TRUNCATE_DIM", "100")
    with pytest.raises(ValueError, match="128/256/512/768"):
        get_backend()


def test_model_path_override_and_unknown_backend(monkeypatch):
    monkeypatch.setenv("EMBEDDING_BACKEND", "gemma")
    monkeypatch.setenv("EMBEDDING_MODEL_PATH", "models/other")
    assert get_backend().model_path == "models/other"
    monkeypatch.delenv("EMBEDDING_MODEL_PATH", raising=False)

    with pytest.raises(ValueError, match="未知的"):
        get_backend("不存在")


def test_truncate_dim_applies_to_the_only_backend(monkeypatch):
    monkeypatch.delenv("EMBEDDING_BACKEND", raising=False)
    monkeypatch.setenv("EMBEDDING_TRUNCATE_DIM", "256")
    config = get_backend()
    assert config.dim == 256
    assert config.truncate_dim == 256


# ------------------------------------------------------------ 上下文增强逻辑
class _StubEmbedder:
    """只借用 Embedder 的纯函数逻辑，不加载任何模型。"""

    @staticmethod
    def build_enhanced_text(node, include_heading=True, include_overlap=True):
        from src.embedder import Embedder

        return Embedder.build_enhanced_text(
            node, include_heading=include_heading, include_overlap=include_overlap
        )

    @staticmethod
    def get_node_text(node):
        from src.embedder import Embedder

        return Embedder.get_node_text(node)

    @staticmethod
    def get_node_images(node):
        from src.embedder import Embedder

        return Embedder.get_node_images(node)


def test_enhanced_text_contains_breadcrumb_content_and_overlap():
    leaf = _leaf_under(
        "总览", "细节", content="这是正文", overlap_prefix="前文片段", overlap_suffix="后文片段"
    )
    text = _StubEmbedder.build_enhanced_text(leaf)

    assert "[文档位置: 总览 > 细节]" in text
    assert "这是正文" in text
    assert "[前文: 前文片段]" in text
    assert "[后文: 后文片段]" in text


def test_enhanced_text_respects_switches():
    leaf = _leaf_under(
        "总览", content="正文", overlap_prefix="前文片段", overlap_suffix="后文片段"
    )

    without_heading = _StubEmbedder.build_enhanced_text(leaf, include_heading=False)
    assert "[文档位置" not in without_heading
    assert "正文" in without_heading

    without_overlap = _StubEmbedder.build_enhanced_text(leaf, include_overlap=False)
    assert "[前文" not in without_overlap
    assert "[后文" not in without_overlap
    assert "[文档位置: 总览]" in without_overlap


def test_block_type_hints_and_node_text():
    table = TableNode(headers=["名称", "数量"], rows=[["甲", "1"]])
    table_text = _StubEmbedder.build_enhanced_text(table)
    assert "[表格内容]" in table_text
    assert "| 名称 | 数量 |" in table_text

    image = ImageNode(image_path="https://example.com/a.png", alt_text="绿方块")
    image_text = _StubEmbedder.build_enhanced_text(image)
    assert "[图片内容]" in image_text
    assert "绿方块" in image_text

    assert _StubEmbedder.get_node_text(TextNode(content="abc")) == "abc"
    assert _StubEmbedder.get_node_text(ParagraphNode(title="仅标题")) == ""


def test_get_node_images_decodes_data_uri_only():
    inline = ImageNode(
        image_path=_png_data_uri(),
        alt_text="内嵌图",
        location=NodeLocation(file_id="f", node_id="n", start_offset=0, end_offset=10),
    )
    images = _StubEmbedder.get_node_images(inline)
    assert len(images) == 1
    assert images[0].size == (64, 48)

    # 远程 URL 不解码
    assert _StubEmbedder.get_node_images(ImageNode(image_path="https://x/y.png")) == []
    # 非图片节点没有图片
    assert _StubEmbedder.get_node_images(TextNode(content="x")) == []


# ------------------------------------------------------------ 向量维度校验
def test_vector_store_rejects_dimension_mismatch(tmp_path):
    doc_store = MarkdownDocumentStore(db_path=str(tmp_path / "docs.db"))
    qdrant_path = str(tmp_path / "qdrant")

    VectorStoreV2(
        collection_name="docs", doc_store=doc_store, vector_size=768, qdrant_path=qdrant_path
    ).close()
    # 同维度可以复用
    VectorStoreV2(
        collection_name="docs", doc_store=doc_store, vector_size=768, qdrant_path=qdrant_path
    ).close()

    with pytest.raises(ValueError, match="向量维度"):
        VectorStoreV2(
            collection_name="docs",
            doc_store=doc_store,
            vector_size=2048,
            qdrant_path=qdrant_path,
        )
    doc_store.close()


# ------------------------------------------------------ gemma 适配层端到端
def _model_available() -> bool:
    return (Path(MODEL_DIR) / "onnx" / "model_quantized.onnx").is_file()


@pytest.mark.skipif(not _model_available(), reason=f"{MODEL_DIR} 不存在")
def test_gemma_backend_end_to_end(monkeypatch):
    monkeypatch.setenv("EMBEDDING_BACKEND", "gemma")
    monkeypatch.delenv("EMBEDDING_TRUNCATE_DIM", raising=False)
    import numpy as np

    from src.embedder import Embedder

    embedder = Embedder(batch_size=2)
    assert embedder.backend_name == "gemma"
    # 默认截断到 512
    assert embedder.dim == 512

    nodes = [
        _leaf_under("手册", "安装", content="安装步骤说明"),
        ImageNode(
            image_path=_png_data_uri(),
            alt_text="示意图",
            location=NodeLocation(file_id="f", node_id="n", start_offset=0, end_offset=10),
        ),
    ]
    vectors = list(embedder.embed_nodes(nodes))
    assert len(vectors) == 2
    assert all(len(vector) == 512 for vector in vectors)

    query = embedder.from_dict("安装步骤", [])
    assert len(query) == 512
    assert -1.0 <= float(np.dot(vectors[0], query)) <= 1.0

    # 官方文档前缀确实被套用
    item = embedder._node_to_item(nodes[0], True, True)
    assert item["text"].startswith("title: none | text: ")

    embedder.close()


@pytest.mark.skipif(not _model_available(), reason=f"{MODEL_DIR} 不存在")
def test_gemma_native_768_available_via_env(monkeypatch):
    """显式要求 768 时必须真的拿到 768，而不是默认的 512。"""
    monkeypatch.setenv("EMBEDDING_BACKEND", "gemma")
    monkeypatch.setenv("EMBEDDING_TRUNCATE_DIM", "768")

    from src.embedder import Embedder

    embedder = Embedder(batch_size=1)
    try:
        assert embedder.dim == 768
        assert len(embedder.from_dict("安装步骤", [])) == 768
    finally:
        embedder.close()
