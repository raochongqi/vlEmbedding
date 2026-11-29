"""测试检索上下文扩展的开销控制。

回归背景：``_expand_context`` 曾对**每个结果**单独扫一次同文件节点
（``final_limit=10`` → 10 次全文件扫描），且每次扫描默认取内容，
实测 1500 点 / 单文件 500 节点时把查询从 28ms 拖到 360ms（12.6x），
每次查询产生约 5000 次内容切片，而这些内容从未被使用。
"""

import os
import tempfile
from uuid import uuid4

import pytest

from src.db.doc_store import MarkdownDocumentStore
from src.db.types import NodeChunk
from src.retriever import ContextRetriever, RetrievalConfig
from src.vector_store_v2 import VectorStoreV2

NODES_PER_DOC = 30


def _build(temp_dir: str, n_docs: int = 3) -> tuple[VectorStoreV2, MarkdownDocumentStore]:
    """造 n_docs 个文档，每个 NODES_PER_DOC 个节点，向量指向不同方向。"""
    doc_store = MarkdownDocumentStore(db_path=os.path.join(temp_dir, "docs.db"))
    store = VectorStoreV2(
        collection_name="expand",
        doc_store=doc_store,
        vector_size=4,
        qdrant_path=os.path.join(temp_dir, "qdrant"),
    )

    for doc_index in range(n_docs):
        file_id = f"doc-{doc_index}"
        segments: list[str] = []
        chunks: list[NodeChunk] = []
        vectors: list[list[float]] = []
        offset = 0
        for node_index in range(NODES_PER_DOC):
            text = f"文档{doc_index}第{node_index}节内容。" * 10
            segments.append(text)
            chunks.append(NodeChunk(
                node_id=str(uuid4()),
                file_id=file_id,
                char_start=offset,
                char_end=offset + len(text),
                node_type="text",
                block_type="text",
                breadcrumb=f"章节{node_index}",
                block_index=node_index,
                total_blocks=NODES_PER_DOC,
            ))
            offset += len(text)
            # 每个文档一个主方向，节点间差异很小
            vector = [0.0] * 4
            vector[doc_index] = 1.0
            vector[(doc_index + 1) % 4] = node_index * 1e-4
            vectors.append(vector)
        doc_store.store_document(file_id, "".join(segments), {"file_name": f"{file_id}.md"})
        store.add(chunks, vectors)

    return store, doc_store


def _close(store: VectorStoreV2) -> None:
    store.doc_store.close()
    store.close()


class TestExpansionCost:
    """上下文扩展不应按结果数重复扫描。"""

    def test_one_scan_per_file_not_per_result(self):
        """10 个结果若来自 3 个文件，只应发生 3 次兄弟扫描。"""
        with tempfile.TemporaryDirectory() as temp_dir:
            store, _ = _build(temp_dir, n_docs=3)
            try:
                calls: list[dict] = []
                original = store.query

                def spy(*args, **kwargs):
                    calls.append(kwargs)
                    return original(*args, **kwargs)

                store.query = spy  # type: ignore[method-assign]

                config = RetrievalConfig(
                    final_limit=10, initial_limit=20, min_score=0.0,
                    expand_context=True, context_window=1,
                )
                hits = ContextRetriever(store, config).retrieve([1.0, 0.0, 0.0, 0.0])

                assert hits, "应有结果"
                distinct_files = {hit.result.file_id for hit in hits}
                # 第一次是粗检索（带 vector），其余都是兄弟扫描（只带 file_id）
                sibling_calls = [c for c in calls if "vector" not in c or c["vector"] is None]
                assert len(sibling_calls) == len(distinct_files), (
                    f"兄弟扫描次数 {len(sibling_calls)} 应等于去重后的文件数 "
                    f"{len(distinct_files)}"
                )
                assert len(sibling_calls) < len(hits) or len(distinct_files) == len(hits)
            finally:
                _close(store)

    def test_sibling_scans_skip_content(self):
        """兄弟扫描必须 include_content=False（内容按需再补）。"""
        with tempfile.TemporaryDirectory() as temp_dir:
            store, _ = _build(temp_dir, n_docs=2)
            try:
                seen: list[bool] = []
                original = store.query

                def spy(*args, **kwargs):
                    if "vector" not in kwargs or kwargs.get("vector") is None:
                        seen.append(kwargs.get("include_content", True))
                    return original(*args, **kwargs)

                store.query = spy  # type: ignore[method-assign]

                ContextRetriever(
                    store,
                    RetrievalConfig(final_limit=6, min_score=0.0, expand_context=True),
                ).retrieve([1.0, 0.0, 0.0, 0.0])

                assert seen, "应发生兄弟扫描"
                assert all(value is False for value in seen), (
                    f"兄弟扫描不应取内容，实际 include_content={seen}"
                )
            finally:
                _close(store)

    def test_adjacent_blocks_still_get_content(self):
        """优化后相邻块的内容仍应按需补齐（不能是空串）。"""
        with tempfile.TemporaryDirectory() as temp_dir:
            store, _ = _build(temp_dir, n_docs=1)
            try:
                hits = ContextRetriever(
                    store,
                    RetrievalConfig(
                        final_limit=3, min_score=0.0,
                        expand_context=True, context_window=1,
                    ),
                ).retrieve([1.0, 0.0, 0.0, 0.0])

                assert hits
                assert any(hit.context_blocks for hit in hits), "应有相邻块"
                for hit in hits:
                    for block in hit.context_blocks:
                        assert block.content, (
                            f"相邻块 {block.block_index} 的内容应已补齐"
                        )
            finally:
                _close(store)

    def test_context_window_is_honored(self):
        """context_window=2 时每侧最多 2 个相邻块。"""
        with tempfile.TemporaryDirectory() as temp_dir:
            store, _ = _build(temp_dir, n_docs=1)
            try:
                config = RetrievalConfig(
                    final_limit=1, min_score=0.0,
                    expand_context=True, context_window=2,
                )
                hits = ContextRetriever(store, config).retrieve([1.0, 0.0, 0.0, 0.0])
                # 取中间某个 block_index，保证两侧都有邻居
                middle = [h for h in hits if h.result.block_index >= 2]
                assert middle
                assert len(middle[0].context_blocks) == 4, (
                    f"context_window=2 应给出 4 个相邻块，"
                    f"实际 {len(middle[0].context_blocks)}"
                )

                config.context_window = 1
                hits = ContextRetriever(store, config).retrieve([1.0, 0.0, 0.0, 0.0])
                middle = [h for h in hits if h.result.block_index >= 1]
                assert middle
                assert len(middle[0].context_blocks) == 2
            finally:
                _close(store)

    def test_empty_results_are_safe(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store, _ = _build(temp_dir, n_docs=1)
            try:
                config = RetrievalConfig(
                    final_limit=5, min_score=2.0,  # 过滤掉全部
                    expand_context=True,
                )
                assert ContextRetriever(store, config).retrieve([1.0, 0.0, 0.0, 0.0]) == []
            finally:
                _close(store)

    def test_get_adjacent_blocks_single_result_path(self):
        """保留的单结果接口也应可用且带内容。"""
        with tempfile.TemporaryDirectory() as temp_dir:
            store, _ = _build(temp_dir, n_docs=1)
            try:
                retriever = ContextRetriever(
                    store, RetrievalConfig(min_score=0.0, expand_context=False)
                )
                results = store.query(vector=[1.0, 0.0, 0.0, 0.0], limit=5)
                middle = [r for r in results if r.block_index >= 1][0]
                adjacent = retriever._get_adjacent_blocks(middle)
                assert adjacent
                assert all(block.content for block in adjacent)
                indexes = {block.block_index for block in adjacent}
                assert middle.block_index - 1 in indexes
                assert middle.block_index + 1 in indexes
            finally:
                _close(store)
