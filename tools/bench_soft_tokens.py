r"""图片 soft token 预算的速度/质量权衡。

对每个 ``max_soft_tokens`` 取值，完整走一遍真实管线（AST 分块 → 嵌入 → Qdrant），
测量入库耗时与 A/B 检索质量（判据与 tools/ab_eval.py 一致）。

用法::

    .\.venv\Scripts\python.exe -u tools\bench_soft_tokens.py
"""

from __future__ import annotations

import os
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("EMBEDDING_BACKEND", "gemma")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import json

from src.document_processor import DocumentProcessor
from src.db.doc_store import MarkdownDocumentStore
from src.embedder import Embedder
from src.vector_store_v2 import VectorStoreV2

CORPUS = Path("eval_corpus/docs")
QUERIES = Path("eval_corpus/queries.jsonl")
BUDGETS = (70, 140, 280)


def evaluate(budget: int, queries: list[dict]) -> dict:
    """用指定预算建库并评测。"""
    with tempfile.TemporaryDirectory() as temp_dir:
        doc_store = MarkdownDocumentStore(db_path=os.path.join(temp_dir, "docs.db"))
        store = VectorStoreV2(
            collection_name="budget",
            doc_store=doc_store,
            vector_size=768,
            qdrant_path=os.path.join(temp_dir, "qdrant"),
        )
        processor = DocumentProcessor()
        embedder = Embedder(max_soft_tokens=budget)

        image_count = 0
        started = time.perf_counter()
        file_names: dict[str, str] = {}
        for path in sorted(CORPUS.glob("*.md")):
            result, _ = processor.process_and_store(
                file_content=path.read_bytes(),
                file_name=path.name,
                doc_store=doc_store,
                vector_store=store,
                embedder=embedder,
            )
            file_names[result.file_id] = path.name
            image_count += sum(1 for chunk in result.node_chunks if chunk.images)
        ingest = time.perf_counter() - started

        ranks: list[int | None] = []
        for item in queries:
            vector = embedder.from_dict(item["query"], [])
            results = store.query(vector=vector, limit=5)
            rank = None
            for index, hit in enumerate(results, 1):
                if file_names.get(hit.file_id) != item["file"]:
                    continue
                marker = item.get("contains")
                if marker and marker not in (hit.content or ""):
                    continue
                rank = index
                break
            ranks.append(rank)

        total = len(ranks)
        report = {
            "budget": budget,
            "images": image_count,
            "ingest": ingest,
            "recall_at_1": sum(1 for r in ranks if r == 1) / total,
            "recall_at_5": sum(1 for r in ranks if r is not None) / total,
            "mrr": sum(1.0 / r for r in ranks if r) / total,
            "ranks": ranks,
        }
        embedder.close()
        store.close()
        doc_store.close()
        return report


def main() -> None:
    queries = [
        json.loads(line)
        for line in QUERIES.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    reports = [evaluate(budget, queries) for budget in BUDGETS]

    print("\n" + "=" * 78)
    print("图片 soft token 预算：速度 vs 检索质量")
    print("=" * 78)
    print(f"{'预算':>6} {'图片数':>7} {'入库(s)':>9} {'Recall@1':>10} {'Recall@5':>10} {'MRR':>8}")
    base = reports[-1]
    for report in reports:
        print(
            f"{report['budget']:>6} {report['images']:>7} {report['ingest']:>9.1f} "
            f"{report['recall_at_1']:>10.3f} {report['recall_at_5']:>10.3f} {report['mrr']:>8.3f}"
        )

    print(f"\n相对默认预算 {base['budget']} 的入库加速：")
    for report in reports:
        print(
            f"  {report['budget']:>4}: {base['ingest'] / report['ingest']:.2f}x  "
            f"（Recall@1 {report['recall_at_1']:.3f} vs {base['recall_at_1']:.3f}）"
        )

    print("\n逐条查询排名（1 = 首位命中，- = 未命中）:")
    print(f"{'查询':<34}" + "".join(f"{r['budget']:>8}" for r in reports))
    for index, item in enumerate(queries):
        row = f"{item['query'][:32]:<34}"
        for report in reports:
            rank = report["ranks"][index]
            row += f"{str(rank) if rank else '-':>8}"
        print(row)


if __name__ == "__main__":
    main()
