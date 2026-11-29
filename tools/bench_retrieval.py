r"""检索质量基准：MRL 截断维度、分数分布、min_score 阈值校验。

纯 numpy 评估，不需要 Qdrant（MRL 截断在数学上等价于对已归一化向量切片后重新归一化）。

用法::

    .\.venv\Scripts\python.exe -u tools\bench_retrieval.py

测量项：
1. MRL 截断到 768/512/256/128 时的 Recall@1 / Recall@5 / MRR。
2. gemma 后端的分数分布：命中节点的分数、非命中节点的分数，
   用于校验检索配置里 ``min_score=0.5`` 这个默认值是否合理。
3. 节点 payload 里 ``importance_score`` 的实际取值分布。
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

os.environ.setdefault("EMBEDDING_BACKEND", "gemma")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np

from src.document_processor import DocumentProcessor
from src.db.types import NodeChunk
from src.embedding_gemma2 import EmbeddingGemma2Embedder
from src.embedder import Embedder

CORPUS = Path("eval_corpus/docs")
QUERIES = Path("eval_corpus/queries.jsonl")
TRUNCATE_DIMS = (768, 512, 256, 128)


def truncate(vectors: np.ndarray, dim: int) -> np.ndarray:
    """MRL 截断 + 重新 L2 归一化（与 EmbeddingGemma2Embedder._postprocess 一致）。"""
    sliced = vectors[:, :dim]
    norms = np.linalg.norm(sliced, axis=1, keepdims=True)
    return sliced / np.maximum(norms, 1e-12)


def main() -> None:
    queries = [
        json.loads(line) for line in QUERIES.read_text(encoding="utf-8").splitlines() if line.strip()
    ]
    print(f"查询数: {len(queries)}")

    processor = DocumentProcessor()
    embedder = Embedder()

    # ---- 收集节点（记录所属文件、块类型、以及 A/B 判据用的**原始切片**） ----
    # 必须走 embedder.embed_nodes，才能让图片节点带上真实图像特征，
    # 与建库时的嵌入完全一致（否则图片节点退化成纯文本嵌入，结论会失真）。
    node_texts: list[str] = []
    node_files: list[str] = []
    node_block_types: list[str] = []
    node_raw_slices: list[str] = []
    vector_rows: list[list[float]] = []
    for path in sorted(CORPUS.glob("*.md")):
        result = processor.process(path.read_bytes(), path.name)
        vectors = list(embedder.embed_nodes(result.nodes))
        for node, chunk, vector in zip(result.nodes, result.node_chunks, vectors):
            node_texts.append(embedder.build_enhanced_text(node, True, True))
            node_files.append(path.name)
            node_block_types.append(chunk.block_type)
            node_raw_slices.append(
                result.markdown_content[chunk.char_start : chunk.char_end]
            )
            vector_rows.append(vector)
    print(f"节点数: {len(node_texts)}")
    doc_vectors = np.asarray(vector_rows, dtype=np.float32)
    query_vectors = np.asarray(
        [embedder.from_dict(item["query"], []) for item in queries], dtype=np.float32
    )
    print(f"向量维度: {doc_vectors.shape[1]}（应为 768）")

    node_files_arr = np.array(node_files)

    # ---- 1. MRL 截断 ----
    print("\n" + "=" * 78)
    print("1. MRL 截断维度对检索质量的影响")
    print("=" * 78)
    print("  A/B 判据   = 与 tools/ab_eval.py 完全一致：Top-N 里首个『属于目标文件』")
    print("               且『**原始切片**含标记』的结果的排名（严格）")
    print("  增强文本判据 = 同样的规则，但含标记检查用的是**建库时嵌入的增强文本**（宽松）")
    print(f"\n{'维度':>6} {'A/B@1':>8} {'A/B@5':>8} {'MRR(A/B)':>10} {'增强@1':>8} {'存储/768':>9}")

    node_raw_arr = np.array(node_raw_slices)
    node_texts_arr = np.array(node_texts)

    def ranks_for(score_rows: np.ndarray, reference: np.ndarray) -> list[int | None]:
        out: list[int | None] = []
        for index, query in enumerate(queries):
            order = np.argsort(-score_rows[index])
            marker = query.get("contains")
            found: int | None = None
            for rank, node_index in enumerate(order, 1):
                if node_files_arr[node_index] != query["file"]:
                    continue
                if marker and marker not in reference[node_index]:
                    continue
                found = rank
                break
            out.append(found)
        return out

    for dim in TRUNCATE_DIMS:
        docs = truncate(doc_vectors, dim)
        qrys = truncate(query_vectors, dim)
        sims = qrys @ docs.T  # 已归一化 -> 余弦

        ab_ranks = ranks_for(sims, node_raw_arr)
        enh_ranks = ranks_for(sims, node_texts_arr)
        total = len(queries)
        ab1 = sum(1 for r in ab_ranks if r == 1) / total
        ab5 = sum(1 for r in ab_ranks if r is not None and r <= 5) / total
        mrr = sum(1.0 / r for r in ab_ranks if r) / total
        enh1 = sum(1 for r in enh_ranks if r == 1) / total
        print(
            f"{dim:>6} {ab1:>8.3f} {ab5:>8.3f} {mrr:>10.3f} {enh1:>8.3f} {dim / 768:>9.2f}"
        )

    # ---- 2. 分数分布 ----
    print("\n" + "=" * 78)
    print("2. 分数分布（768 维原始输出，已 L2 归一化）")
    print("=" * 78)
    sims = query_vectors @ doc_vectors.T

    top1_scores: list[float] = []
    correct_scores: list[float] = []
    best_wrong_scores: list[float] = []
    marked_scores: list[float] = []
    for index, query in enumerate(queries):
        row = sims[index]
        order = np.argsort(-row)
        top1_scores.append(float(row[order[0]]))
        mask = node_files_arr == query["file"]
        correct_scores.append(float(row[mask].max()))
        wrong = row[~mask]
        best_wrong_scores.append(float(wrong.max()) if wrong.size else float("nan"))

        marker = query.get("contains") or ""
        marked = np.array([
            (node_files_arr[i] == query["file"]) and (marker in node_raw_arr[i])
            for i in range(len(node_texts))
        ])
        if marked.any():
            marked_scores.append(float(row[marked].max()))

    def describe(name: str, values: list[float]) -> None:
        arr = np.array(values)
        print(
            f"{name:>16}: min={arr.min():.4f} p25={np.percentile(arr, 25):.4f} "
            f"中位={np.median(arr):.4f} p75={np.percentile(arr, 75):.4f} max={arr.max():.4f}"
        )

    describe("Top-1 分数", top1_scores)
    describe("命中节点最高分", correct_scores)
    describe("含标记节点分", marked_scores)
    describe("最佳错误节点分", best_wrong_scores)

    below = sum(1 for s in marked_scores if s < 0.5)
    tail = "  ← min_score=0.5 会把这些查询的正确结果全部过滤掉" if below else ""
    print(f"\n含标记节点分数 < 0.5 的查询数: {below}/{len(marked_scores)}{tail}")

    noise = sum(1 for s in best_wrong_scores if s >= 0.5)
    tail = "  ← min_score=0.5 挡不住这些噪声" if noise else ""
    print(f"错误节点分数 >= 0.5 的查询数: {noise}/{len(queries)}{tail}")
    print(f"含标记节点分与最佳错误分之差: "
          f"中位={np.median(np.array(marked_scores) - np.array(best_wrong_scores)):.4f}")

    # ---- 3. importance_score ----
    print("\n" + "=" * 78)
    print("3. NodeChunk.importance_score 实际取值")
    print("=" * 78)
    values = set()
    for path in sorted(CORPUS.glob("*.md")):
        result = processor.process(path.read_bytes(), path.name)
        for node in result.nodes:
            chunk = NodeChunk.from_node(node=node, file_id="probe")
            values.add(chunk.importance_score)
    print(f"语料中出现过的 importance_score 取值: {sorted(values)}")
    print(
        "→ 恒为 1.0 时，检索里的 importance_boost(=score*0.2) 对所有节点是同一个常数，"
        "不会改变任何排序；min_importance 过滤也永远不生效。"
    )

    # ---- 4. 重排公式对精度的影响 ----
    print("\n" + "=" * 78)
    print("4. ContextRetriever 重排公式对 contains@1 的影响")
    print("=" * 78)
    print("公式: reranked = score * type_weight(block_type) + importance_score * 0.2")
    print("（importance_score 恒为 1.0，故第二项对所有节点是同一常数）\n")

    sims = query_vectors @ doc_vectors.T
    types_arr = np.array(node_block_types)
    type_counts = {t: int((types_arr == t).sum()) for t in sorted(set(node_block_types))}
    print(f"节点块类型分布: {type_counts}\n")

    def contains_at_1(weight_map: dict[str, float], importance_weight: float) -> float:
        """按给定权重计算 A/B 判据下的 Recall@1。"""
        weights = np.array([weight_map.get(t, 1.0) for t in node_block_types])
        hits = 0
        for index, query in enumerate(queries):
            score = sims[index] * weights + 1.0 * importance_weight
            order = np.argsort(-score)
            marker = query.get("contains") or ""
            for rank, node_index in enumerate(order):
                if node_files_arr[node_index] != query["file"]:
                    continue
                if marker and marker not in node_raw_arr[node_index]:
                    continue
                hits += rank == 0
                break
        return hits / len(queries)

    current = {"table": 1.1, "image": 1.05, "mixed": 1.08, "text": 1.0}
    variants: list[tuple[str, dict[str, float], float]] = [
        ("纯余弦（无重排）", {}, 0.0),
        ("当前权重 + importance 0.2", current, 0.2),
        ("当前权重，无 importance", current, 0.0),
        ("权重全 1.0（等价关闭重排）", {}, 0.2),
        ("仅 table 1.1", {"table": 1.1}, 0.2),
        ("仅 image 1.05", {"image": 1.05}, 0.2),
        ("仅 mixed 1.08", {"mixed": 1.08}, 0.2),
    ]
    for label, weight_map, imp in variants:
        print(f"{label:>26}: contains@1 = {contains_at_1(weight_map, imp):.3f}")

    embedder.close()


if __name__ == "__main__":
    main()
