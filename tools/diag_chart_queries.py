r"""诊断：为什么图表类查询在完整管线里掉到第 2，而纯余弦是第 1。

对 3 条已知掉排名的查询，同时打印**纯向量检索**与**ContextRetriever 管线**的
Top-3，并标注每条的：
  - 余弦分 / 重排分
  - block_type（决定 type_weight）
  - **从 doc_store 切出的原始内容**是否含标记（A/B 的判据）
  - **建库时实际嵌入的增强文本**是否含标记（另一套判据）

用法::

    .\.venv\Scripts\python.exe -u tools\diag_chart_queries.py
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("EMBEDDING_BACKEND", "gemma")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.document_processor import DocumentProcessor
from src.db.doc_store import MarkdownDocumentStore
from src.embedder import Embedder
from src.retriever import ContextRetriever, RetrievalConfig
from src.vector_store_v2 import VectorStoreV2

CORPUS = Path("eval_corpus/docs")

# 在完整管线里掉到第 2 的查询
SUSPECTS = [
    ("各大区营收占比的饼图", "revenue_region.md", "饼图"),
    ("哪个季度营收最高", "revenue_quarterly.md", "柱状图"),
    ("占比最高的是哪个大区", "revenue_region.md", "饼图"),
]


def main() -> None:
    with tempfile.TemporaryDirectory() as temp_dir:
        doc_store = MarkdownDocumentStore(db_path=os.path.join(temp_dir, "docs.db"))
        store = VectorStoreV2(
            collection_name="diag",
            doc_store=doc_store,
            vector_size=768,
            qdrant_path=os.path.join(temp_dir, "qdrant"),
        )
        processor = DocumentProcessor()
        embedder = Embedder()

        # 建库，并记下每个节点实际嵌入的增强文本
        enhanced_by_node: dict[str, str] = {}
        file_names: dict[str, str] = {}
        for path in sorted(CORPUS.glob("*.md")):
            result, node_ids = processor.process_and_store(
                file_content=path.read_bytes(),
                file_name=path.name,
                doc_store=doc_store,
                vector_store=store,
                embedder=embedder,
            )
            file_names[result.file_id] = path.name
            for node, node_id in zip(result.nodes, node_ids):
                enhanced_by_node[node_id] = embedder.build_enhanced_text(node, True, True)

        for query_text, target_file, marker in SUSPECTS:
            print("=" * 78)
            print(f"查询: {query_text}   目标文件: {target_file}   标记: {marker}")
            print("=" * 78)

            vector = embedder.from_dict(query_text, [])

            print("\n-- 纯向量检索（Top-3）--")
            for rank, hit in enumerate(store.query(vector=vector, limit=3), 1):
                raw = hit.content or ""
                enhanced = enhanced_by_node.get(hit.node_id, "")
                print(
                    f"  [{rank}] 余弦={hit.score:.4f} type={hit.block_type:>5} "
                    f"block#{hit.block_index} file={file_names.get(hit.file_id, '?')}"
                )
                print(f"      原始切片含标记: {'是' if marker in raw else '否'}   "
                      f"增强文本含标记: {'是' if marker in enhanced else '否'}")
                print(f"      原始切片: {raw[:90]!r}")

            print("\n-- ContextRetriever 管线（默认配置，Top-3）--")
            config = RetrievalConfig(final_limit=3)
            retriever = ContextRetriever(store, config)
            for rank, enhanced_hit in enumerate(
                retriever.retrieve(vector, query_text=query_text), 1
            ):
                hit = enhanced_hit.result
                raw = hit.content or ""
                enhanced = enhanced_by_node.get(hit.node_id, "")
                print(
                    f"  [{rank}] 重排={enhanced_hit.score:.4f} 余弦={hit.score:.4f} "
                    f"type={hit.block_type:>5} block#{hit.block_index} "
                    f"file={file_names.get(hit.file_id, '?')}"
                )
                print(f"      原始切片含标记: {'是' if marker in raw else '否'}   "
                      f"增强文本含标记: {'是' if marker in enhanced else '否'}")
                print(f"      原始切片: {raw[:90]!r}")
            print()

        embedder.close()
        store.close()
        doc_store.close()


if __name__ == "__main__":
    main()
