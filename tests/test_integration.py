"""集成测试：文档处理 → 分块 → 嵌入 → 存储 → 查询 的完整流程。

本文件移植自早期 AST 版本，做了三处适配：

1. 去掉只针对 llama.cpp server 的用例与 ``LlamaCppEmbedder`` 导入；
2. ``Embedder(server_url=...)`` → ``Embedder(backend="gemma")``（ONNX int8 / CPU）；
3. 修正 ``NodeLocation`` 的多余字段（``token_start``/``token_end`` 在当前 nodes.py 中已不存在，
   原文件因长期被 skip 而未暴露），并把 ``vector_size`` 改为跟随后端维度。

模型缺失时整组跳过。
"""

from __future__ import annotations

import base64
import io
import os
import tempfile
from pathlib import Path
from uuid import uuid4

import pytest

from src.config import get_backend
from src.db.doc_store import MarkdownDocumentStore
from src.document_processor import DocumentProcessor
from src.embedder import Embedder
from src.vector_store_v2 import VectorStoreV2

MODEL_DIR = Path("models/gemmaEmbedding")
BACKEND = "gemma"


def _model_available() -> bool:
    return (MODEL_DIR / "onnx" / "model_quantized.onnx").is_file()


requires_model = pytest.mark.skipif(
    not _model_available(), reason=f"{MODEL_DIR} 下的 int8 ONNX 模型不存在"
)


@pytest.fixture
def embedder():
    instance = Embedder(backend=BACKEND)
    yield instance
    instance.close()


@pytest.fixture
def stores(tmp_path):
    doc_store = MarkdownDocumentStore(db_path=os.path.join(tmp_path, "docs.db"))
    vector_store = VectorStoreV2(
        collection_name="test_integration",
        doc_store=doc_store,
        # 跟随后端维度，而不是写死 768——否则改 MRL 截断维度就会整组失败
        vector_size=get_backend(BACKEND).dim,
        qdrant_path=os.path.join(tmp_path, "qdrant"),
    )
    yield doc_store, vector_store
    vector_store.close()
    doc_store.close()


class TestEmbedderWithNodes:
    """Embedder 处理 AST 节点"""

    @requires_model
    def test_embed_text_nodes(self, embedder):
        from src.md_ast.nodes import NodeLocation, TextNode

        file_id = str(uuid4())
        nodes = [
            TextNode(
                content="This is the first text node.",
                location=NodeLocation(
                    file_id=file_id, node_id=str(uuid4()), start_offset=0, end_offset=30
                ),
            ),
            TextNode(
                content="This is the second text node.",
                location=NodeLocation(
                    file_id=file_id, node_id=str(uuid4()), start_offset=31, end_offset=60
                ),
            ),
        ]

        vectors = list(embedder.embed_nodes(nodes))

        assert len(vectors) == 2
        assert all(len(vector) == embedder.dim for vector in vectors)

    @requires_model
    def test_embed_image_nodes(self, embedder):
        from PIL import Image

        from src.md_ast.nodes import ImageNode, NodeLocation

        image = Image.new("RGB", (100, 100), color="green")
        buffer = io.BytesIO()
        image.save(buffer, format="WEBP", quality=90)
        encoded = base64.b64encode(buffer.getvalue()).decode("utf-8")

        nodes = [
            ImageNode(
                image_path=f"data:image/webp;base64,{encoded}",
                alt_text="Test image",
                caption="A green square",
                location=NodeLocation(
                    file_id=str(uuid4()), node_id=str(uuid4()), start_offset=0, end_offset=100
                ),
            )
        ]

        vectors = list(embedder.embed_nodes(nodes))

        assert len(vectors) == 1
        assert len(vectors[0]) == embedder.dim


class TestDocumentProcessorIntegration:
    """DocumentProcessor 完整流程"""

    @requires_model
    def test_process_and_store(self, embedder, stores):
        doc_store, vector_store = stores
        processor = DocumentProcessor()

        markdown_content = b"""# Introduction

This is the introduction section with some text.

## Main Content

This section contains the main content.

### Subsection

Additional details and explanations.
"""

        result = processor.process(markdown_content, "test.md")

        assert len(result.node_chunks) > 0
        assert result.markdown_content == markdown_content.decode("utf-8")

        node_ids = processor.store(result, doc_store, vector_store, embedder)

        assert len(node_ids) == len(result.node_chunks)
        assert doc_store.count() == 1
        assert vector_store.count() == len(result.node_chunks)

        for chunk in result.node_chunks:
            if chunk.char_end > chunk.char_start:
                stored = doc_store.get_content_slice(
                    result.file_id, chunk.char_start, chunk.char_end
                )
                assert len(stored) > 0

    @requires_model
    def test_query_after_store(self, embedder, stores):
        doc_store, vector_store = stores
        processor = DocumentProcessor()

        markdown_content = b"""# Machine Learning

Machine learning is a subset of artificial intelligence.

## Deep Learning

Deep learning uses neural networks with multiple layers.
"""

        result = processor.process(markdown_content, "ml.md")
        processor.store(result, doc_store, vector_store, embedder)

        query_vector = embedder.embed_query("What is machine learning?")
        search_results = vector_store.query(
            vector=query_vector, limit=5, include_content=True
        )

        assert len(search_results) > 0
        for item in search_results:
            assert item.node_id != ""
            assert item.score >= 0
            if item.char_end > item.char_start:
                assert len(item.content) > 0


class TestEndToEnd:
    """端到端"""

    @requires_model
    def test_full_pipeline(self, embedder, stores):
        doc_store, vector_store = stores
        processor = DocumentProcessor()

        doc1 = b"""# Python Programming

Python is a high-level programming language.

## Features

- Easy to learn
- Dynamic typing
- Large ecosystem
"""

        doc2 = b"""# JavaScript Guide

JavaScript is the language of the web.

## Basics

- Variables and functions
- DOM manipulation
- Event handling
"""

        result1, ids1 = processor.process_and_store(
            doc1, "python.md", doc_store, vector_store, embedder
        )
        result2, ids2 = processor.process_and_store(
            doc2, "javascript.md", doc_store, vector_store, embedder
        )

        assert doc_store.count() == 2
        assert vector_store.count() == len(ids1) + len(ids2)

        query_vector = embedder.embed_query("programming language features")
        results = vector_store.query(vector=query_vector, limit=5)
        assert len(results) > 0

        python_results = vector_store.query(file_id=result1.file_id, limit=10)
        assert len(python_results) == len(ids1)

    @requires_model
    def test_query_returns_sliceable_content(self, embedder, stores):
        """检索结果能按 char 偏移从 doc_store 取回内容（图片链路的往返验证）。"""
        from PIL import Image

        doc_store, vector_store = stores
        processor = DocumentProcessor()

        buffer = io.BytesIO()
        Image.new("RGB", (32, 32), (10, 120, 200)).save(buffer, format="PNG")
        encoded = base64.b64encode(buffer.getvalue()).decode("ascii")

        markdown = (
            "# Handbook\n\nSee the diagram below.\n\n"
            f"![chart](data:image/png;base64,{encoded})\n"
        )
        result = processor.process(markdown.encode("utf-8"), "handbook.md")
        processor.store(result, doc_store, vector_store, embedder)

        results = vector_store.query(vector=embedder.embed_query("diagram"), limit=5)
        assert results

        fetched = 0
        for item in results:
            if item.char_end > item.char_start:
                content = doc_store.get_content_slice(
                    item.file_id, item.char_start, item.char_end
                )
                fetched += 1 if content else 0
        assert fetched > 0
