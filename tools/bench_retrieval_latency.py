r"""检索延迟基准：上下文扩展（相邻块）的实际开销。

不需要嵌入模型——直接写入随机向量，只测量检索链路本身的开销，
因此结果不受同机其他负载影响。

用法::

    .\.venv\Scripts\python.exe -u tools\bench_retrieval_latency.py

背景：``ContextRetriever._get_adjacent_blocks`` 对**每个**结果都调用一次
``vector_store.query(file_id=...)``，而该调用默认 ``include_content=True``，
会为扫到的每个兄弟节点做一次 SQLite 读取 + zlib 解压 + 字符串切片。
``final_limit=10`` 时最坏是 10 × sibling_scan_limit 次内容切片，
但 ``context_blocks`` 的内容在 CLI/MCP 里**从未被使用**（只用了 len()）。
"""

from __future__ import annotations

import os
import statistics
import sys
import tempfile
import time
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np

from src.db.doc_store import MarkdownDocumentStore
from src.db.types import NodeChunk
from src.retriever import ContextRetriever, RetrievalConfig
from src.vector_store_v2 import VectorStoreV2

VECTOR_SIZE = 768
NODES_PER_DOC = 500
N_DOCS = 3


def build_store(temp_dir: str) -> tuple[VectorStoreV2, MarkdownDocumentStore]:
    """造一个 N_DOCS × NODES_PER_DOC 的集合（随机向量，内容为可切片的文本）。"""
    doc_store = MarkdownDocumentStore(db_path=os.path.join(temp_dir, "docs.db"))
    store = VectorStoreV2(
        collection_name="latency",
        doc_store=doc_store,
        vector_size=VECTOR_SIZE,
        qdrant_path=os.path.join(temp_dir, "qdrant"),
    )

    rng = np.random.default_rng(0)
    for doc_index in range(N_DOCS):
        file_id = f"doc-{doc_index}"
        segments: list[str] = []
        chunks: list[NodeChunk] = []
        vectors: list[list[float]] = []
        offset = 0
        for node_index in range(NODES_PER_DOC):
            text = f"文档{doc_index}第{node_index}节内容。" * 20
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
            vector = rng.normal(size=VECTOR_SIZE).astype(np.float32)
            vectors.append((vector / np.linalg.norm(vector)).tolist())
        doc_store.store_document(file_id, "".join(segments), {"file_name": f"{file_id}.md"})
        store.add(chunks, vectors)

    return store, doc_store


def count_slices(doc_store: MarkdownDocumentStore) -> list[int]:
    """包装 get_content_slice，返回一个可读的调用计数器。"""
    counter = [0]
    original = doc_store.get_content_slice

    def wrapped(*args, **kwargs):
        counter[0] += 1
        return original(*args, **kwargs)

    doc_store.get_content_slice = wrapped  # type: ignore[method-assign]
    return counter


def main() -> None:
    rng = np.random.default_rng(1)
    query = rng.normal(size=VECTOR_SIZE).astype(np.float32)
    query = (query / np.linalg.norm(query)).tolist()

    with tempfile.TemporaryDirectory() as temp_dir:
        store, doc_store = build_store(temp_dir)
        try:
            run(store, doc_store, query)
        finally:
            store.close()
            doc_store.close()


def run(store: VectorStoreV2, doc_store: MarkdownDocumentStore, query: list[float]) -> None:
    print(f"集合规模: {N_DOCS} 文档 × {NODES_PER_DOC} 节点 = {store.count()} 点")

    counter = count_slices(doc_store)

    for expand in (False, True):
        config = RetrievalConfig(
            final_limit=10, initial_limit=20, min_score=0.0,
            expand_context=expand, context_window=1,
        )
        retriever = ContextRetriever(store, config)

        # 预热
        retriever.retrieve(query)

        counter[0] = 0
        times = []
        hits: list = []
        for _ in range(5):
            start = time.perf_counter()
            hits = retriever.retrieve(query)
            times.append(time.perf_counter() - start)
        median = statistics.median(times)
        print(
            f"expand_context={str(expand):>5}: {median * 1000:>7.1f} ms  "
            f"get_content_slice 调用 {counter[0] // 5:>5} 次/查询  "
            f"返回 {len(hits)} 条  相邻块 {sum(len(h.context_blocks) for h in hits)} 个"
        )

    # 单次兄弟扫描（不取内容）的成本，用于估算修复后的上限
    file_id = "doc-0"
    counter[0] = 0
    start = time.perf_counter()
    for _ in range(10):
        store.query(file_id=file_id, limit=500, include_content=False)
    without_content = (time.perf_counter() - start) / 10

    counter[0] = 0
    start = time.perf_counter()
    for _ in range(10):
        store.query(file_id=file_id, limit=500, include_content=True)
    with_content = (time.perf_counter() - start) / 10

    print(
        f"\n单文件兄弟扫描（{NODES_PER_DOC} 节点）: "
        f"include_content=False {without_content * 1000:.1f} ms / "
        f"include_content=True {with_content * 1000:.1f} ms  "
        f"({with_content / without_content:.1f}x)"
    )
    print(f"该次扫描的内容切片次数: {counter[0] // 10} 次")


if __name__ == "__main__":
    main()
