"""嵌入检索评测（AST 新栈，EmbeddingGemma 2 / ONNX int8）。

流程：文件 → ``DocumentProcessor``（AST 解析 + 聚合/分割）→ ``embedder.embed_nodes``
（含标题路径/前后文/块类型增强）→ ``VectorStoreV2``（Qdrant 向量）+ ``MarkdownDocumentStore``
（SQLite 原文切片）。

标注查询（JSONL，每行）::

    {"query": "...", "file": "xxx.md", "contains": "可选片段"}

``file`` 为**原始文件名**；命中判定 = 结果的 ``file_id`` 能映射到该文件名，
且（若给了 ``contains``）切片内容包含该片段。

用法::

    python tools/make_eval_corpus.py --out eval_corpus
    python tools/ab_eval.py --docs eval_corpus/docs --queries eval_corpus/queries.jsonl

两个后端各自使用独立的临时 Qdrant / SQLite，不会污染 ``./data``。
"""

from __future__ import annotations

import argparse
import gc
import json
import shutil
import statistics
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.config import get_backend  # noqa: E402
from src.db.doc_store import MarkdownDocumentStore  # noqa: E402
from src.document_processor import DocumentProcessor  # noqa: E402
from src.embedder import Embedder  # noqa: E402
from src.vector_store_v2 import VectorStoreV2  # noqa: E402


def load_queries(path: Path) -> list[dict]:
    """读取标注查询。"""
    queries = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        try:
            item = json.loads(line)
        except json.JSONDecodeError as error:
            raise ValueError(f"{path}:{line_number} 不是合法 JSON: {error}") from error
        if "query" not in item or "file" not in item:
            raise ValueError(f"{path}:{line_number} 必须包含 query 与 file 字段")
        queries.append(item)
    if not queries:
        raise ValueError(f"{path} 中没有有效查询")
    return queries


def evaluate_backend(
    backend: str,
    docs: list[Path],
    queries: list[dict],
    top_k: int,
    workdir: Path,
) -> dict:
    """用指定后端跑完整入库 + 检索。"""
    config = get_backend(backend)
    print(f"\n{'=' * 72}\n后端 {config.name}（{config.dim} 维，模型 {config.model_path}）\n{'=' * 72}")

    started = time.perf_counter()
    embedder = Embedder(backend=backend)
    doc_store = MarkdownDocumentStore(db_path=str(workdir / f"docs_{backend}.db"))
    store = VectorStoreV2(
        collection_name=f"ab_{backend}",
        doc_store=doc_store,
        vector_size=config.dim,
        qdrant_path=str(workdir / f"qdrant_{backend}"),
    )
    load_seconds = time.perf_counter() - started

    processor = DocumentProcessor()
    file_names: dict[str, str] = {}

    started = time.perf_counter()
    node_total = 0
    image_nodes = 0
    for document in docs:
        result = processor.process(document.read_bytes(), document.name)
        node_ids = processor.store(result, doc_store, store, embedder)
        node_total += len(node_ids)
        image_nodes += sum(1 for chunk in result.node_chunks if chunk.images)
        file_names[result.file_id] = document.name
        print(
            f"  入库 {document.name}: {len(node_ids)} 节点"
            f"（含图 {sum(1 for c in result.node_chunks if c.images)}）"
        )
    ingest_seconds = time.perf_counter() - started

    ranks: list[int | None] = []
    latencies: list[float] = []
    for item in queries:
        started = time.perf_counter()
        vector = embedder.from_dict(item["query"], [])
        results = store.query(vector=vector, limit=top_k)
        latencies.append((time.perf_counter() - started) * 1000)

        expected_contains = item.get("contains")
        rank = None
        for index, result in enumerate(results, 1):
            if file_names.get(result.file_id) != item["file"]:
                continue
            if expected_contains and expected_contains not in (result.content or ""):
                continue
            rank = index
            break
        ranks.append(rank)

    store.close()
    doc_store.close()
    embedder.close()
    del store, doc_store, embedder
    gc.collect()

    total = len(ranks)
    return {
        "backend": config.name,
        "dim": config.dim,
        "load_seconds": load_seconds,
        "ingest_seconds": ingest_seconds,
        "node_total": node_total,
        "image_nodes": image_nodes,
        "recall_at_1": sum(1 for rank in ranks if rank == 1) / total,
        "recall_at_k": sum(1 for rank in ranks if rank is not None) / total,
        "mrr": sum(1.0 / rank for rank in ranks if rank) / total,
        "query_latency_ms": statistics.mean(latencies),
        "ranks": ranks,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="嵌入后端 A/B 评测（AST 新栈）")
    parser.add_argument("--docs", required=True, help="文档目录")
    parser.add_argument("--queries", required=True, help="标注查询 JSONL")
    parser.add_argument(
        "--backends",
        default="gemma",
        help="逗号分隔的后端名（现只有 gemma；保留该参数便于将来加后端）",
    )
    parser.add_argument("--top-k", type=int, default=5, help="召回条数（默认 5）")
    parser.add_argument("--workdir", default=None, help="工作目录（默认用临时目录并在结束时清理）")
    parser.add_argument("--keep-workdir", action="store_true", help="保留工作目录便于排查")
    args = parser.parse_args()

    docs_dir = Path(args.docs)
    if not docs_dir.is_dir():
        raise SystemExit(f"文档目录不存在: {docs_dir}")

    docs = sorted(
        path
        for path in docs_dir.iterdir()
        if path.is_file() and path.suffix.lower() in {".md", ".pdf", ".docx", ".xlsx", ".xls"}
    )
    if not docs:
        raise SystemExit(f"{docs_dir} 下没有可用文档（.md/.pdf/.docx/.xlsx/.xls）")

    queries = load_queries(Path(args.queries))
    print(f"语料: {len(docs)} 篇文档, {len(queries)} 条查询, top_k={args.top_k}")

    if args.workdir:
        workdir = Path(args.workdir)
        workdir.mkdir(parents=True, exist_ok=True)
        cleanup = False
    else:
        workdir = Path(tempfile.mkdtemp(prefix="ab_eval_"))
        cleanup = not args.keep_workdir
    print(f"工作目录: {workdir}")

    reports = []
    try:
        for backend in [name.strip() for name in args.backends.split(",") if name.strip()]:
            reports.append(evaluate_backend(backend, docs, queries, args.top_k, workdir))
    finally:
        if cleanup:
            shutil.rmtree(workdir, ignore_errors=True)

    print(f"\n{'=' * 72}\n汇总\n{'=' * 72}")
    header = (
        f"{'后端':<8}{'维度':>6}{'Recall@1':>10}{'Recall@' + str(args.top_k):>11}"
        f"{'MRR':>8}{'节点数':>8}{'入库(s)':>10}{'查询(ms)':>10}{'载入(s)':>9}"
    )
    print(header)
    for report in reports:
        print(
            f"{report['backend']:<8}{report['dim']:>6}"
            f"{report['recall_at_1']:>10.3f}{report['recall_at_k']:>11.3f}{report['mrr']:>8.3f}"
            f"{report['node_total']:>8}{report['ingest_seconds']:>10.1f}"
            f"{report['query_latency_ms']:>10.0f}{report['load_seconds']:>9.1f}"
        )

    print(f"\n{'=' * 72}\n逐条查询命中排名（1 = 首位命中，- = 未命中）\n{'=' * 72}")
    names = [report["backend"] for report in reports]
    print(f"{'查询':<32}" + "".join(f"{name:>10}" for name in names))
    for index, query in enumerate(queries):
        row = f"{query['query'][:30]:<32}"
        for report in reports:
            rank = report["ranks"][index]
            row += f"{str(rank) if rank else '-':>10}"
        print(row)


if __name__ == "__main__":
    main()
