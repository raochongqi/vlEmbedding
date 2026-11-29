r"""分块长度 × MRL 维度 的匹配关系。

回答的问题：**块越长，是不是就需要越高的维度？** 256 维在什么块长度下开始不够用？

设计要点（避免重蹈第 12 节的评测陷阱）：
* 合成语料，每个文档**只有一个**标记（唯一配置编号），因此"命中"不存在歧义；
* 每个小节正文被撑到远超 128 token，使 ``max_tokens`` 真正生效
  （小节太短时该参数完全不起作用——第一版就是这么失败的）；
* 多个文档共用同一套"方面"词表但系统名不同，检索不是简单对上系统名即可；
* 每个配置都**校验标记唯一性**，唯一性不成立就直接报错而不是给出错误结论。

同时量化一个隐藏问题：分块用的 token 估算是 **tiktoken cl100k_base**，
而模型吃的是 **gemma SentencePiece**，两者单位并不一致。

> 说明：切分发生在**段落边界**上，所以能实现的块大小是"连续若干段之和"。
> 因此这里的上限取成单段估算长度（约 113 cl100k）的整数倍，
> 否则 128/256/512 会塌缩成同一个结果（第一版就是这么失败的）。

用法::

    .\.venv\Scripts\python.exe -u tools/bench_chunk_dim.py
"""

from __future__ import annotations

import os
import statistics
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("EMBEDDING_BACKEND", "gemma")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np

from src.document_processor import DocumentProcessor
from src.embedder import Embedder
from src.md_ast.transforms import estimate_tokens

# 单段正文约 113 cl100k token，取整数倍让块大小真正拉开
MAX_TOKENS_CHOICES = (115, 230, 345, 460, 690, 1140)
DIMS = (768, 512, 256, 128)
BODY_REPEATS = 6

SYSTEMS = [
    "Aurora 网关", "Borealis 队列", "Cascade 存储", "Delta 调度器",
    "Ember 缓存", "Fjord 检索", "Glacier 归档", "Harbor 注册中心",
    "Ion 配置中心", "Juniper 日志", "Kestrel 任务", "Lumen 指标",
    "Mistral 网关", "Nimbus 队列", "Onyx 存储", "Pallas 调度器",
]
ASPECTS = ["限流阈值", "重试退避", "备份策略", "健康检查"]

# 每个方面的固定正文（彼此不同），后面再用带编号的巡检记录把块撑长
ASPECT_BODY = {
    "限流阈值": "该组件的入口限流按令牌桶实现，桶容量与补充速率在发布窗口内保持稳定，"
                "超出部分直接拒绝并计入拒绝计数，监控面板上以红色曲线呈现。",
    "重试退避": "下游调用失败时采用指数退避重试，首次间隔与最大间隔均可在运行时调整，"
                "重试次数上限与熔断阈值共同决定最终失败面。",
    "备份策略": "数据备份按全量与增量交替执行，保留周期与异地副本的同步延迟要求"
                "在容量规划文档中另有说明。",
    "健康检查": "健康检查分为存活与就绪两类，探测间隔与失败阈值决定了摘除节点的速度，"
                "探针超时会直接触发实例重建。",
}


def build_corpus(root: Path, body_repeats: int = BODY_REPEATS) -> list[dict[str, str]]:
    """生成合成语料，返回每篇的 {path, marker, query}。"""
    root.mkdir(parents=True, exist_ok=True)
    items: list[dict[str, str]] = []

    for doc_index, system in enumerate(SYSTEMS):
        marker = f"CFG-{doc_index:02d}-7741"
        marker_aspect_index = doc_index % len(ASPECTS)

        lines = [f"# {system} 运行手册", ""]
        lines.append(f"{system} 的日常运维说明如下，各小节对应一个独立方面。")
        lines.append("")

        for aspect_index, aspect in enumerate(ASPECTS):
            lines.append(f"## {aspect}")
            lines.append("")
            if aspect_index == marker_aspect_index:
                lines.append(
                    f"{system} 在「{aspect}」上的配置编号为 **{marker}**，"
                    f"变更该编号对应参数需要走审批流程。"
                )
            else:
                lines.append(f"{system} 在「{aspect}」上遵循统一基线，无特殊例外。")
            lines.append("")
            lines.append(ASPECT_BODY[aspect])
            lines.append("")
            for record in range(body_repeats):
                lines.append(
                    f"第 {record + 1} 期巡检记录：{system} 的{aspect}指标在"
                    f"第 {record * 3 + doc_index} 天处于正常区间，"
                    f"值班工程师编号 E{doc_index:02d}{record:02d} 已完成确认并归档。"
                )
            lines.append("")

        path = root / f"doc_{doc_index:02d}.md"
        path.write_text("\n".join(lines), encoding="utf-8")
        items.append({
            "path": str(path),
            "marker": marker,
            "query": f"{system} 的{ASPECTS[marker_aspect_index]}配置编号是多少",
        })

    return items


def gemma_lengths(tokenizer, texts: list[str]) -> list[int]:
    return [len(tokenizer(text, padding=False)["input_ids"]) for text in texts]


def main() -> None:
    with tempfile.TemporaryDirectory() as temp_dir:
        corpus_dir = Path(temp_dir) / "corpus"
        items = build_corpus(corpus_dir)
        embedder = Embedder()
        processor = DocumentProcessor()
        tokenizer = embedder._gemma._tokenizer

        try:
            query_vectors = np.asarray(
                [embedder.from_dict(item["query"], []) for item in items],
                dtype=np.float32,
            )

            print("=" * 100)
            print("分块长度 × MRL 维度：Recall@1（标记唯一，命中无歧义）")
            print("=" * 100)

            rows: list[dict] = []
            for max_tokens in MAX_TOKENS_CHOICES:
                node_texts: list[str] = []
                node_files: list[str] = []
                vectors: list[list[float]] = []
                file_marker: dict[str, str] = {}

                for item in items:
                    path = Path(item["path"])
                    result = processor.process(
                        path.read_bytes(), path.name, max_tokens=max_tokens
                    )
                    file_marker[result.file_id] = item["marker"]
                    for chunk, vector in zip(
                        result.node_chunks, embedder.embed_nodes(result.nodes)
                    ):
                        node_texts.append(
                            result.markdown_content[chunk.char_start : chunk.char_end]
                        )
                        node_files.append(result.file_id)
                        vectors.append(vector)

                doc_vectors = np.asarray(vectors, dtype=np.float32)
                actual = gemma_lengths(tokenizer, node_texts)
                estimated = [estimate_tokens(text) for text in node_texts]

                # --- 标记唯一性校验 ---
                bad = {}
                for item in items:
                    count = sum(1 for text in node_texts if item["marker"] in text)
                    if count != 1:
                        bad[item["marker"]] = count
                if bad:
                    raise AssertionError(
                        f"max_tokens={max_tokens} 下标记不唯一，评测无效: {bad}"
                    )

                files_arr = np.array(node_files)
                row: dict = {
                    "max_tokens": max_tokens,
                    "nodes": len(node_texts),
                    "median": int(statistics.median(actual)),
                    "min": min(actual),
                    "max": max(actual),
                    "cl100k_median": int(statistics.median(estimated)),
                    "cl100k_max": max(estimated),
                }

                for dim in DIMS:
                    docs = doc_vectors[:, :dim]
                    docs = docs / np.maximum(
                        np.linalg.norm(docs, axis=1, keepdims=True), 1e-12
                    )
                    qrys = query_vectors[:, :dim]
                    qrys = qrys / np.maximum(
                        np.linalg.norm(qrys, axis=1, keepdims=True), 1e-12
                    )
                    sim = qrys @ docs.T

                    hits = 0
                    rr = 0.0
                    for index, item in enumerate(items):
                        target_file = next(
                            fid for fid, m in file_marker.items() if m == item["marker"]
                        )
                        order = np.argsort(-sim[index])
                        rank = None
                        for position, node_index in enumerate(order, 1):
                            if files_arr[node_index] != target_file:
                                continue
                            if item["marker"] not in node_texts[node_index]:
                                continue
                            rank = position
                            break
                        hits += rank == 1
                        rr += 1.0 / rank if rank else 0.0
                    row[f"dim{dim}"] = hits / len(items)
                    row[f"mrr{dim}"] = rr / len(items)

                rows.append(row)
                print(
                    f"  max_tokens={max_tokens:>5} (cl100k): 节点 {len(node_texts):>4} 个 | "
                    f"实际 gemma 长度 中位={row['median']:>5} 范围={row['min']}–{row['max']} | "
                    f"cl100k 中位={row['cl100k_median']:>5} 最大={row['cl100k_max']}"
                )

            print("\n" + "-" * 100)
            print("Recall@1")
            header = f"{'cl100k 上限':>11} {'gemma 中位':>10} {'节点数':>7}"
            for dim in DIMS:
                header += f"{'d' + str(dim):>9}"
            print(header)
            print("-" * len(header))
            for row in rows:
                line = f"{row['max_tokens']:>11} {row['median']:>10} {row['nodes']:>7}"
                for dim in DIMS:
                    line += f"{row[f'dim{dim}']:>9.3f}"
                print(line)

            print("\nMRR")
            print(header)
            print("-" * len(header))
            for row in rows:
                line = f"{row['max_tokens']:>11} {row['median']:>10} {row['nodes']:>7}"
                for dim in DIMS:
                    line += f"{row[f'mrr{dim}']:>9.3f}"
                print(line)

            print("\n各维度相对 768 的平均 Recall@1 变化（跨全部块长度）：")
            for dim in DIMS:
                delta = statistics.mean(row[f"dim{dim}"] - row["dim768"] for row in rows)
                print(f"  dim={dim:>3}: {delta:+.3f}")

            print("\ncl100k 估算 vs gemma 实际 token 数（分块参数用的是前者）：")
            ratios = [row["cl100k_median"] / row["median"] for row in rows]
            print(f"  合成中文语料 cl100k/gemma 中位比值: {statistics.mean(ratios):.3f}")

            # 顺带测一段英文，说明该比值与语种相关
            english = (
                "The gateway enforces rate limits with a token bucket whose capacity and "
                "refill rate stay fixed during a release window; excess requests are "
                "rejected immediately and counted toward the rejection metric shown on "
                "the monitoring dashboard as a red curve. Retries use exponential "
                "backoff with configurable initial and maximum intervals, and the retry "
                "ceiling together with the circuit breaker threshold determines the "
                "final failure surface for the downstream dependency."
            )
            cn_sample = (
                "该组件的入口限流按令牌桶实现，桶容量与补充速率在发布窗口内保持稳定，"
                "超出部分直接拒绝并计入拒绝计数，监控面板上以红色曲线呈现。"
            )
            en_cl = estimate_tokens(english)
            en_gm = gemma_lengths(tokenizer, [english])[0]
            cn_cl = estimate_tokens(cn_sample)
            cn_gm = gemma_lengths(tokenizer, [cn_sample])[0]
            print(f"  英文样本: cl100k={en_cl}  gemma={en_gm}  比值={en_cl / en_gm:.3f}")
            print(f"  中文样本: cl100k={cn_cl}  gemma={cn_gm}  比值={cn_cl / cn_gm:.3f}")
            print("  → 比值 > 1 表示 cl100k 高估，实际块比 max_tokens 声称的更短。")
        finally:
            embedder.close()


if __name__ == "__main__":
    main()
