"""老 ARM 预检 · 第 3 步（最强）：在目标平台上跑**真实的 Embedder**。

前两步只验 onnxruntime 本身；这一步走完整链路：配置 → 分词器 → 图像预处理器
（PIL 版，不需要 torch）→ 两个 ONNX 编码器 → 512 维归一化向量。

在镜像里跑（模型与依赖都是镜像内那份）：

    docker run --rm --platform linux/arm64 -e QEMU_CPU=cortex-a53 \
      --entrypoint python vl-embedding-api:latest /app/tools/arm64_probe/acceptance.py

真机上直接跑（不带 QEMU_CPU）：

    docker run --rm --entrypoint python vl-embedding-api:latest \
      /app/tools/arm64_probe/acceptance.py

任何一步 SIGILL 都会让容器以非零码退出（`Illegal instruction`）。
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

# 直接 `python tools/arm64_probe/acceptance.py` 时，sys.path 里只有脚本所在目录，
# 仓库根不在其中（`python -m` 才会带上 CWD）。这里显式补上，脚本因此在哪都能跑。
REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

from src.config import get_backend, get_ort_threads  # noqa: E402
from src.embedder import Embedder  # noqa: E402

EXPECTED_DIM = 512


def main() -> int:
    config = get_backend()
    print(f"后端: {config.name} 模型={config.model_path} 维度={config.dim}", flush=True)
    print(f"ONNX 线程: {get_ort_threads() or '按可见核数自决'}", flush=True)

    # 逐步打印并 flush：QEMU 下每一步都可能跑几十秒，看不到进度会以为卡死
    started = time.perf_counter()
    embedder = Embedder()
    print(f"模型载入: {time.perf_counter() - started:.1f}s", flush=True)

    # 文本查询向量
    started = time.perf_counter()
    text_vector = np.asarray(embedder.from_dict("令牌桶限流是怎么实现的", []))
    text_seconds = time.perf_counter() - started
    print(f"文本编码完成: {text_seconds:.1f}s", flush=True)

    # 图片查询向量（这条会走视觉塔 + PIL 图像预处理器）
    image = Image.fromarray(np.zeros((140, 200, 3), dtype=np.uint8))
    started = time.perf_counter()
    image_vector = np.asarray(embedder.from_dict("", [image]))
    image_seconds = time.perf_counter() - started
    print(f"图片编码完成: {image_seconds:.1f}s", flush=True)

    embedder.close()

    print(f"文本向量: {text_vector.shape} 范数={np.linalg.norm(text_vector):.6f} 用时 {text_seconds:.1f}s")
    print(f"图片向量: {image_vector.shape} 范数={np.linalg.norm(image_vector):.6f} 用时 {image_seconds:.1f}s")

    problems = []
    for label, vector in (("文本", text_vector), ("图片", image_vector)):
        if vector.shape != (EXPECTED_DIM,):
            problems.append(f"{label}向量维度应为 {EXPECTED_DIM}，实际 {vector.shape}")
        if not np.isfinite(vector).all():
            problems.append(f"{label}向量含 NaN/Inf")
        norm = float(np.linalg.norm(vector))
        if not 0.99 < norm < 1.01:
            problems.append(f"{label}向量未归一化，范数={norm}")

    if problems:
        print("\n[FAIL] " + "\n       ".join(problems))
        return 1

    print("\n[PASS] 完整的嵌入式链路在本平台跑通（无 Illegal instruction，向量有限且已归一化）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
