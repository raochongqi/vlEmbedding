"""运行配置：嵌入后端的模型目录、向量维度与图片预算。

本仓库**只用 EmbeddingGemma 2**（``google/embeddinggemma-2``，ONNX int8 / 纯 CPU）：
边缘与容器目标没有 GPU，Qwen3-VL-Embedding-2B（2B / PyTorch / 4bit）那条路线已移除，
连带 torch / bitsandbytes 等重量级依赖一并去掉。

配置项：

* ``EMBEDDING_MODEL_PATH`` —— 覆盖模型目录
* ``EMBEDDING_TRUNCATE_DIM`` —— MRL 截断维度 768/512/256/128。
  **默认 512**（官方降幅仅 −0.3%/文本、−0.5%/图像、−1.1%/多模态，实测排名与 768 一致）。
  **128 不推荐**：官方多模态整体降 22.6%（"128d 仅适合纯文本"），
  而本仓库图片节点与文本共享同一向量空间。
* ``EMBEDDING_MAX_SOFT_TOKENS`` —— 每张图的视觉 soft token 预算
  70/140/280/560/1120。**这是图片编码速度的主要开关**：实测单张图表 70→1.9s、
  140→2.8s、280（默认）→4.8s。调低可显著加速入库，代价是图像细节减少。
* ``EMBEDDING_BACKEND`` —— 只接受 ``gemma``。保留它是因为：
  万一以后再加后端，维度与集合的绑定关系需要这个显式开关；
  写错的值会立刻报错，而不是静默用默认值。

注意：向量的维度决定 Qdrant 集合的结构。改 ``EMBEDDING_TRUNCATE_DIM``
会让旧集合打不开（``VectorStore`` 会给出明确报错），需要删集合重建。
"""

from __future__ import annotations

import os
from dataclasses import dataclass, replace

DEFAULT_BACKEND = "gemma"
BACKEND_ENV = "EMBEDDING_BACKEND"
MODEL_PATH_ENV = "EMBEDDING_MODEL_PATH"
TRUNCATE_DIM_ENV = "EMBEDDING_TRUNCATE_DIM"
MAX_SOFT_TOKENS_ENV = "EMBEDDING_MAX_SOFT_TOKENS"
ORT_THREADS_ENV = "EMBEDDING_ORT_THREADS"

SUPPORTED_SOFT_TOKENS = (70, 140, 280, 560, 1120)
SUPPORTED_TRUNCATE_DIMS = (128, 256, 512, 768)


def get_ort_threads() -> int | None:
    """ONNX Runtime 的 intra-op 线程数（``EMBEDDING_ORT_THREADS``）。

    默认 ``None``：让 ORT 按可见核数自行决定。容器/QEMU 环境下建议设成 2——
    ORT 的线程池会自旋，模拟执行时自旋被放大（dataManager 的 batch-render
    因为 Rust/Rayon 线程池踩过同一个坑，最后靠限核解决）。真机原生执行时
    这个值只是封顶，不影响功能。

    Returns:
        线程数；未设置返回 ``None``

    Raises:
        ValueError: 取值不是 >= 1 的整数
    """
    raw = os.getenv(ORT_THREADS_ENV)
    if raw is None or not raw.strip():
        return None
    try:
        value = int(raw)
    except ValueError as error:
        raise ValueError(f"{ORT_THREADS_ENV} 必须是整数，收到 {raw!r}") from error
    if value < 1:
        raise ValueError(f"{ORT_THREADS_ENV} 必须 >= 1，收到 {value}")
    return value


@dataclass(frozen=True)
class BackendConfig:
    """一个嵌入后端的配置。

    ``dim`` 是**派生属性**（``truncate_dim or native_dim``），不是字段——
    否则"原生 768 但默认截断到 512"时，把截断维度改回 768 会算错
    （``truncate_dim=None`` 会回落到被当成默认值的 512）。

    Attributes:
        name: 后端名（``gemma``）
        model_path: 模型目录
        native_dim: 模型原生输出维度
        truncate_dim: MRL 截断维度；``None`` 表示用原生维度
        max_soft_tokens: 每张图的视觉 soft token 预算；``None`` 表示用模型默认值
    """

    name: str
    model_path: str
    native_dim: int
    truncate_dim: int | None = None
    max_soft_tokens: int | None = None

    @property
    def dim(self) -> int:
        """实际输出向量维度。"""
        return self.truncate_dim or self.native_dim


_BACKENDS: dict[str, BackendConfig] = {
    # gemma 默认截断到 512：官方降幅仅 −0.3%(文本)/−0.5%(图像)/−1.1%(多模态)，
    # 且本仓库两个独立语料实测与 768 维排名完全一致，省 1.5 倍存储。
    # 128 不可用（官方多模态 −22.6%）。
    "gemma": BackendConfig(
        name="gemma",
        model_path="models/gemmaEmbedding",
        native_dim=768,
        truncate_dim=512,
    ),
}


def get_backend(name: str | None = None) -> BackendConfig:
    """解析当前生效的后端配置。

    Args:
        name: 显式指定后端名；``None`` 时读 ``EMBEDDING_BACKEND``，再退回默认值

    Returns:
        BackendConfig 实例

    Raises:
        ValueError: 后端名未知，或截断维度／图片预算非法
    """
    key = (name or os.getenv(BACKEND_ENV) or DEFAULT_BACKEND).strip().lower()
    if key not in _BACKENDS:
        raise ValueError(
            f"未知的 {BACKEND_ENV}: {key!r}，可选 {sorted(_BACKENDS)}"
        )

    base = _BACKENDS[key]
    model_path = os.getenv(MODEL_PATH_ENV) or base.model_path

    truncate_dim = base.truncate_dim
    raw_truncate = os.getenv(TRUNCATE_DIM_ENV)
    if raw_truncate:
        try:
            truncate_dim = int(raw_truncate)
        except ValueError as error:
            raise ValueError(
                f"{TRUNCATE_DIM_ENV} 必须是整数，收到 {raw_truncate!r}"
            ) from error
        if truncate_dim not in SUPPORTED_TRUNCATE_DIMS:
            raise ValueError(
                f"{TRUNCATE_DIM_ENV} 必须是 "
                f"{'/'.join(str(dim) for dim in SUPPORTED_TRUNCATE_DIMS)} 之一，"
                f"收到 {truncate_dim}"
            )
        if truncate_dim == base.native_dim:
            truncate_dim = None

    max_soft_tokens: int | None = None
    raw_soft = os.getenv(MAX_SOFT_TOKENS_ENV)
    if raw_soft:
        try:
            max_soft_tokens = int(raw_soft)
        except ValueError as error:
            raise ValueError(
                f"{MAX_SOFT_TOKENS_ENV} 必须是整数，收到 {raw_soft!r}"
            ) from error
        if max_soft_tokens not in SUPPORTED_SOFT_TOKENS:
            raise ValueError(
                f"{MAX_SOFT_TOKENS_ENV} 必须是 {SUPPORTED_SOFT_TOKENS} 之一，"
                f"收到 {max_soft_tokens}"
            )

    return replace(
        base,
        model_path=model_path,
        truncate_dim=truncate_dim,
        max_soft_tokens=max_soft_tokens,
    )


def available_backends() -> list[str]:
    """返回可用后端名列表。"""
    return sorted(_BACKENDS)
