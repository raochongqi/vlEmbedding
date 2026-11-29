"""测试可插拔重排序接口（src/reranker.py 与 ContextRetriever 的接线）"""

import os
import tempfile
from uuid import NAMESPACE_DNS, uuid5

import pytest

from src.db.doc_store import MarkdownDocumentStore
from src.db.types import NodeChunk
from src.reranker import (
    CallableReranker,
    NoOpReranker,
    Reranker,
    get_reranker,
    set_reranker,
)
from src.retriever import ContextRetriever, RetrievalConfig
from src.vector_store_v2 import VectorStoreV2


@pytest.fixture(autouse=True)
def restore_default_reranker():
    """每个用例后恢复进程级默认重排序器，避免相互污染。"""
    yield
    set_reranker(None)


def _nid(index: int) -> str:
    """确定性的合法 UUID。

    Qdrant 的 point id 必须是 UUID，用 uuid5 生成可预测的 ID，
    这样断言里也能直接引用。
    """
    return str(uuid5(NAMESPACE_DNS, f"rerank-test-node-{index}"))


def _close(store: VectorStoreV2) -> None:
    """关闭文档库与向量库。

    Windows 上不关闭 SQLite 连接会导致 TemporaryDirectory 删除失败
    （PermissionError WinError 32）；Qdrant 本地模式也用 portalocker 锁文件，
    必须显式 close。
    """
    store.doc_store.close()
    store.close()


def _make_store(temp_dir: str, count: int = 4) -> VectorStoreV2:
    """建一个小集合：count 个节点，向量相似度依次递减。"""
    doc_store = MarkdownDocumentStore(db_path=os.path.join(temp_dir, "docs.db"))
    store = VectorStoreV2(
        collection_name="rerank_test",
        doc_store=doc_store,
        vector_size=4,
        qdrant_path=os.path.join(temp_dir, "qdrant"),
    )

    chunks = []
    content_parts = []
    vectors = []
    for i in range(count):
        text = f"节点{i}的内容" * 8
        content_parts.append(text)
        chunks.append(NodeChunk(
            node_id=_nid(i),
            file_id="doc-1",
            char_start=sum(len(p) for p in content_parts) - len(text),
            char_end=sum(len(p) for p in content_parts),
            node_type="text",
            block_type="text",
            breadcrumb=f"章节{i}",
            block_index=i,
            total_blocks=count,
        ))
        # 第 0 个与查询最接近，依次递减
        vectors.append([1.0 - i * 0.2, 0.1 * i, 0.0, 0.0])

    doc_store.store_document("doc-1", "".join(content_parts), {"file_name": "doc.md"})
    store.add(chunks, vectors)
    return store


class TestRerankerProtocol:
    """接口本身的行为。"""

    def test_noop_is_default_and_satisfies_protocol(self):
        assert isinstance(get_reranker(), NoOpReranker)
        assert isinstance(NoOpReranker(), Reranker)
        assert get_reranker().name == "none"

    def test_noop_returns_zero_scores(self):
        scores = NoOpReranker().rerank("q", ["a", "b"])
        assert scores == [0.0, 0.0]

    def test_callable_adapter(self):
        adapter = CallableReranker(lambda q, docs: [0.5] * len(docs), name="fn")
        assert isinstance(adapter, Reranker)
        assert adapter.name == "fn"
        assert adapter.rerank("q", ["a", "b", "c"]) == [0.5, 0.5, 0.5]

    def test_set_reranker_and_reset(self):
        set_reranker(CallableReranker(lambda q, d: [1.0] * len(d), name="custom"))
        assert get_reranker().name == "custom"
        set_reranker(None)
        assert isinstance(get_reranker(), NoOpReranker)

    def test_set_none_restores_noop_instance(self):
        set_reranker(CallableReranker(lambda q, d: [1.0] * len(d)))
        set_reranker(None)
        assert isinstance(get_reranker(), NoOpReranker)


class TestRetrieverWithoutReranker:
    """默认（无 reranker）时行为必须与接入前完全一致。"""

    def test_default_is_noop_and_scores_unchanged(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = _make_store(temp_dir)
            try:
                config = RetrievalConfig(final_limit=4, min_score=0.0, expand_context=False)
                retriever = ContextRetriever(store, config)

                assert isinstance(retriever.reranker, NoOpReranker)
                hits = retriever.retrieve([1.0, 0.0, 0.0, 0.0], query_text="节点0")
                assert hits, "应返回结果"

                # 无 reranker 时 reranked_score 只由 type_weight + importance 决定
                for hit in hits:
                    expected = hit.result.score * 1.0 + hit.result.importance_score * 0.2
                    assert hit.reranked_score == pytest.approx(expected)

                # 相似度最高的节点应排第一
                assert hits[0].result.node_id == _nid(0)
            finally:
                _close(store)

    def test_noop_ignores_query_text(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = _make_store(temp_dir)
            try:
                config = RetrievalConfig(final_limit=4, min_score=0.0, expand_context=False)
                retriever = ContextRetriever(store, config)
                with_text = retriever.retrieve([1.0, 0.0, 0.0, 0.0], query_text="随便")
                without = retriever.retrieve([1.0, 0.0, 0.0, 0.0])
                assert [h.node_id for h in with_text] == [h.node_id for h in without]
            finally:
                _close(store)


class TestRetrieverWithReranker:
    """注入 reranker 后的接线正确性。"""

    def test_reranker_can_change_order(self):
        """reranker 把最不相似的节点评为最高分时，它应排到第一。"""
        with tempfile.TemporaryDirectory() as temp_dir:
            store = _make_store(temp_dir)
            try:
                # 反转：让 node-3 得分最高
                def reverse_by_index(query, documents):
                    return [float(i) for i in range(len(documents))]

                config = RetrievalConfig(
                    final_limit=4, min_score=0.0, expand_context=False,
                    rerank_weight=0.9,
                )
                retriever = ContextRetriever(
                    store, config,
                    reranker=CallableReranker(reverse_by_index, name="reverse"),
                )
                hits = retriever.retrieve([1.0, 0.0, 0.0, 0.0], query_text="节点0")
                assert hits[0].result.node_id == _nid(3)
            finally:
                _close(store)

    def test_rerank_weight_zero_keeps_vector_order(self):
        """rerank_weight=0 时 reranker 不应影响顺序。"""
        with tempfile.TemporaryDirectory() as temp_dir:
            store = _make_store(temp_dir)
            try:
                config = RetrievalConfig(
                    final_limit=4, min_score=0.0, expand_context=False,
                    rerank_weight=0.0,
                )
                retriever = ContextRetriever(
                    store, config,
                    reranker=CallableReranker(
                        lambda q, d: [float(i) for i in range(len(d))], name="reverse"
                    ),
                )
                hits = retriever.retrieve([1.0, 0.0, 0.0, 0.0], query_text="节点0")
                assert hits[0].result.node_id == _nid(0)
            finally:
                _close(store)

    def test_scores_are_minmax_normalized(self):
        """reranker 返回原始 logits（可为负）时应被归一化到 [0, 1]。"""
        with tempfile.TemporaryDirectory() as temp_dir:
            store = _make_store(temp_dir)
            try:
                config = RetrievalConfig(final_limit=4, min_score=0.0, expand_context=False)
                retriever = ContextRetriever(store, config)
                normalized = retriever._normalize([-5.0, 0.0, 5.0, 10.0])
                assert normalized == [0.0, pytest.approx(1 / 3), pytest.approx(2 / 3), 1.0]
            finally:
                _close(store)

    def test_all_equal_scores_do_not_divide_by_zero(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = _make_store(temp_dir)
            try:
                retriever = ContextRetriever(
                    store, RetrievalConfig(final_limit=4, min_score=0.0, expand_context=False)
                )
                assert retriever._normalize([3.0, 3.0, 3.0]) == [1.0, 1.0, 1.0]
            finally:
                _close(store)

    def test_document_text_includes_breadcrumb(self):
        """候选文本应带标题路径（与建库时的增强文本保持一致）。"""
        with tempfile.TemporaryDirectory() as temp_dir:
            store = _make_store(temp_dir)
            try:
                retriever = ContextRetriever(
                    store, RetrievalConfig(final_limit=4, min_score=0.0, expand_context=False)
                )
                hits = retriever.retrieve([1.0, 0.0, 0.0, 0.0])
                doc = retriever._rerank_document(hits[0].result)
                assert doc.startswith("[文档位置: 章节0]")
                assert "节点0的内容" in doc
            finally:
                _close(store)

    def test_document_text_respects_max_chars(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = _make_store(temp_dir)
            try:
                retriever = ContextRetriever(
                    store,
                    RetrievalConfig(
                        final_limit=4, min_score=0.0, expand_context=False,
                        rerank_max_chars=20,
                    ),
                )
                hits = retriever.retrieve([1.0, 0.0, 0.0, 0.0])
                assert len(retriever._rerank_document(hits[0].result)) == 20
            finally:
                _close(store)

    def test_reranker_receives_query_and_documents(self):
        """确认 query 与候选文本确实被传给了 reranker。"""
        captured = {}

        def spy(query, documents):
            captured["query"] = query
            captured["documents"] = list(documents)
            return [0.1] * len(documents)

        with tempfile.TemporaryDirectory() as temp_dir:
            store = _make_store(temp_dir)
            try:
                retriever = ContextRetriever(
                    store,
                    RetrievalConfig(final_limit=4, min_score=0.0, expand_context=False),
                    reranker=CallableReranker(spy, name="spy"),
                )
                retriever.retrieve([1.0, 0.0, 0.0, 0.0], query_text="我的查询")
                assert captured["query"] == "我的查询"
                assert len(captured["documents"]) == 4
                assert all(d.startswith("[文档位置: ") for d in captured["documents"])
            finally:
                _close(store)


class TestRerankerFailSafe:
    """reranker 出错绝不能中断检索链路。"""

    def test_exception_falls_back_to_vector_order(self):
        def boom(query, documents):
            raise RuntimeError("模型炸了")

        with tempfile.TemporaryDirectory() as temp_dir:
            store = _make_store(temp_dir)
            try:
                retriever = ContextRetriever(
                    store,
                    RetrievalConfig(final_limit=4, min_score=0.0, expand_context=False),
                    reranker=CallableReranker(boom, name="boom"),
                )
                hits = retriever.retrieve([1.0, 0.0, 0.0, 0.0], query_text="q")
                assert hits[0].result.node_id == _nid(0), "应回退到纯向量排序"
            finally:
                _close(store)

    def test_length_mismatch_is_ignored(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = _make_store(temp_dir)
            try:
                retriever = ContextRetriever(
                    store,
                    RetrievalConfig(final_limit=4, min_score=0.0, expand_context=False),
                    reranker=CallableReranker(lambda q, d: [1.0], name="short"),
                )
                hits = retriever.retrieve([1.0, 0.0, 0.0, 0.0], query_text="q")
                assert hits[0].result.node_id == _nid(0)
            finally:
                _close(store)

    def test_missing_query_text_skips_rerank(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = _make_store(temp_dir)
            try:
                retriever = ContextRetriever(
                    store,
                    RetrievalConfig(final_limit=4, min_score=0.0, expand_context=False),
                    reranker=CallableReranker(
                        lambda q, d: [float(i) for i in range(len(d))], name="reverse"
                    ),
                )
                # 未提供 query_text -> 跳过重排，顺序仍是向量顺序
                hits = retriever.retrieve([1.0, 0.0, 0.0, 0.0])
                assert hits[0].result.node_id == _nid(0)
            finally:
                _close(store)

    def test_empty_results_are_safe(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = _make_store(temp_dir)
            try:
                retriever = ContextRetriever(
                    store,
                    RetrievalConfig(final_limit=4, min_score=0.0, expand_context=False),
                    reranker=CallableReranker(lambda q, d: [], name="empty"),
                )
                # 高阈值过滤掉全部候选
                retriever.config.min_score = 2.0
                hits = retriever.retrieve([1.0, 0.0, 0.0, 0.0], query_text="q")
                assert hits == []
            finally:
                _close(store)


class TestRerankerViaProcessDefault:
    """通过 set_reranker() 的全局装配点生效。"""

    def test_global_reranker_is_picked_up(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = _make_store(temp_dir)
            try:
                set_reranker(CallableReranker(
                    lambda q, d: [float(i) for i in range(len(d))], name="reverse"
                ))
                config = RetrievalConfig(
                    final_limit=4, min_score=0.0, expand_context=False,
                    rerank_weight=0.9,
                )
                retriever = ContextRetriever(store, config)
                assert retriever.reranker.name == "reverse"
                hits = retriever.retrieve([1.0, 0.0, 0.0, 0.0], query_text="q")
                assert hits[0].result.node_id == _nid(3)
            finally:
                _close(store)
