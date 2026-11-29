r"""编码速度基准：文本批处理与图片 soft token 预算。

只读测量脚本，不修改任何状态。用法::

    .\.venv\Scripts\python.exe -u tools\bench_encoding.py

测量项：
1. 真实语料（eval_corpus）文本编码：**文档顺序批处理** vs **按长度排序批处理**。
   先给出与运行时无关的解析值（padding 放大倍数），再给交错测量的墙钟时间，
   以降低同机其他任务带来的噪声。
2. 图片编码耗时随 ``max_soft_tokens``（70/140/280）的变化，以及实际 soft token 数。

注意：本机可能同时运行其他重负载任务，墙钟数字仅供横向比较，勿当绝对性能。
"""

from __future__ import annotations

import os
import statistics
import sys
import time
from pathlib import Path

os.environ.setdefault("EMBEDDING_BACKEND", "gemma")

# 允许直接以脚本方式运行（python tools/bench_encoding.py）
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np
from PIL import Image

from src.document_processor import DocumentProcessor
from src.embedding_gemma2 import EmbeddingGemma2Embedder
from src.embedder import Embedder

CORPUS = Path("eval_corpus/docs")


def collect_items() -> list[dict]:
    """用真实文档跑 AST 管线，取出实际会被嵌入的条目。"""
    processor = DocumentProcessor()
    embedder = Embedder()
    items: list[dict] = []
    for path in sorted(CORPUS.glob("*.md")):
        result = processor.process(path.read_bytes(), path.name)
        for node in result.nodes:
            items.append(embedder._node_to_item(node, True, True))
    embedder.close()
    return items


def bench_text() -> None:
    print("=" * 78)
    print("1. 文本编码：文档顺序 vs 按 token 长度排序")
    print("=" * 78)

    items = collect_items()
    all_count = len(items)
    # 纯文本测量：图片节点会走视觉塔（每张约 4s），会完全淹没文本差异
    image_count = sum(1 for item in items if item["image"])
    items = [item for item in items if not item["image"]]
    print(f"真实语料节点数: {all_count}  (来自 {len(list(CORPUS.glob('*.md')))} 篇文档)")
    print(f"其中图片节点 {image_count} 个已剔除，纯文本节点 {len(items)} 个用于本项测量")

    # 语料中含图片节点，必须加载视觉塔（否则 _prepare_item 会拒绝）
    with EmbeddingGemma2Embedder("models/gemmaEmbedding") as model:
        tokenizer = model._tokenizer
        lengths = [
            len(tokenizer(item["text"], padding=False)["input_ids"]) for item in items
        ]
        lengths_arr = np.array(lengths)

        batch_size = model.batch_size
        print(f"batch_size = {batch_size}")
        print(
            f"token 长度: min={lengths_arr.min()} 中位={int(np.median(lengths_arr))} "
            f"max={lengths_arr.max()} 均值={lengths_arr.mean():.0f}"
        )

        doc_order = list(range(len(items)))
        sorted_order = sorted(range(len(items)), key=lambda i: lengths[i])

        def pad_waste(order: list[int]) -> float:
            """按该顺序分批时：实际计算 token 数 / 有效 token 数。"""
            effective = padded = 0
            for start in range(0, len(order), batch_size):
                batch = order[start : start + batch_size]
                width = max(lengths[i] for i in batch)
                effective += sum(lengths[i] for i in batch)
                padded += width * len(batch)
            return padded / effective

        waste_doc = pad_waste(doc_order)
        waste_sorted = pad_waste(sorted_order)
        print(f"\n[解析值] 文档顺序 padding 放大: {waste_doc:.2f}x")
        print(f"[解析值] 长度排序 padding 放大: {waste_sorted:.2f}x")
        print(f"[解析值] 理论加速上限: {waste_doc / waste_sorted:.2f}x")

        sorted_items = [items[i] for i in sorted_order]

        def encode_doc() -> None:
            model.encode(items, batch_size=batch_size)

        def encode_sorted() -> None:
            model.encode(sorted_items, batch_size=batch_size)

        model.encode(items[:4], batch_size=4)  # 预热

        # 交错测量：降低同机其他负载造成的系统性偏差
        doc_times: list[float] = []
        sorted_times: list[float] = []
        for _ in range(3):
            start = time.perf_counter()
            encode_doc()
            doc_times.append(time.perf_counter() - start)

            start = time.perf_counter()
            encode_sorted()
            sorted_times.append(time.perf_counter() - start)

        med_doc = statistics.median(doc_times)
        med_sorted = statistics.median(sorted_times)
        print(f"\n[墙钟] 文档顺序: {med_doc:.3f}s ({med_doc / len(items) * 1000:.0f} ms/节点) "
              f"各次={[round(t, 3) for t in doc_times]}")
        print(f"[墙钟] 长度排序: {med_sorted:.3f}s ({med_sorted / len(items) * 1000:.0f} ms/节点) "
              f"各次={[round(t, 3) for t in sorted_times]}")
        print(f"[墙钟] 实测加速: {med_doc / med_sorted:.2f}x")

        print("\n批大小扫描（文档顺序，各 2 次取中位数）:")
        for size in (8, 16, 32, 64):
            times = []
            for _ in range(2):
                start = time.perf_counter()
                model.encode(items, batch_size=size)
                times.append(time.perf_counter() - start)
            t = statistics.median(times)
            print(f"  batch_size={size:3d}: {t:.3f}s  ({t / len(items) * 1000:.0f} ms/节点)")


def find_chart() -> Image.Image | None:
    """从真实语料里取一张图表。"""
    for name in ("revenue_region.md", "perf_latency.md", "perf_error_rate.md"):
        path = CORPUS / name
        if not path.exists():
            continue
        result = DocumentProcessor().process(path.read_bytes(), name)
        for node in result.nodes:
            images = Embedder.get_node_images(node)
            if images:
                print(f"使用 {name} 中的图片: {images[0].size}")
                return images[0]
    return None


def bench_images() -> None:
    print("\n" + "=" * 78)
    print("2. 图片编码：max_soft_tokens 预算的影响")
    print("=" * 78)

    chart = find_chart()
    if chart is None:
        chart = Image.new("RGB", (900, 600), (240, 240, 240))
        print("语料中无图片，使用合成图 900x600")

    print(f"\n{'预算':>6} {'pixel_values':>16} {'soft tokens':>12} {'单张耗时':>10}")
    for budget in (70, 140, 280):
        with EmbeddingGemma2Embedder(
            "models/gemmaEmbedding", max_soft_tokens=budget
        ) as model:
            processed = model._image_processor(
                images=[chart], max_soft_tokens=budget, return_tensors="np"
            )
            shape = processed["pixel_values"].shape
            counts = [int(v) for v in np.atleast_1d(processed["num_soft_tokens_per_image"])]

            item = {"text": "<|image|>", "image": [chart]}
            model.encode([item])  # 预热
            times = []
            for _ in range(3):
                start = time.perf_counter()
                model.encode([item])
                times.append(time.perf_counter() - start)
            print(f"{budget:>6} {str(shape):>16} {counts[0]:>12} "
                  f"{statistics.median(times) * 1000:>9.0f}ms")


if __name__ == "__main__":
    bench_text()
    bench_images()
