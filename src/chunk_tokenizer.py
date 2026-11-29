"""分块用的 token 估算器。

背景
----
``md_ast`` 的分块参数 ``max_tokens`` 由 ``transforms.estimate_tokens`` 计数。
默认实现是 **tiktoken cl100k_base**——它与模型真正使用的分词器**不是同一个**：

============  ==========  ==========  ============
内容          cl100k      gemma       比值
============  ==========  ==========  ============
中文（真实语料） 58          39          1.44
中文（合成语料） 113         87          1.32
一段中文样本    78          43          1.81
一段英文样本    76          77          0.99
============  ==========  ==========  ============

即**中文下 cl100k 高估约 1.3–1.8 倍**，``max_tokens=512`` 实际只产出约 355 个
gemma token。估算偏保守所以不会撑爆上下文预算，但"512"名不副实，
而且白白浪费了上下文容量。

本模块提供把分块计数换成**模型自带分词器**的能力。分词器文件随模型一起下载
（``models/gemmaEmbedding/tokenizer.json``，32MB），``transformers`` 已是本仓库依赖，
因此**不需要新增任何依赖或下载**。

速度代价可忽略：实测 gemma 分词器比 tiktoken 慢 2.4–4.7 倍，但绝对值只有
约 6.5 ms / 12600 字符，而嵌入一个节点约 150 ms——相差两三个数量级。

用法::

    from src.chunk_tokenizer import configure_chunk_tokenizer

    configure_chunk_tokenizer()          # 按当前 EMBEDDING_BACKEND 自动选择
    configure_chunk_tokenizer("cl100k")  # 强制用 tiktoken
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from .config import get_backend
from .md_ast.transforms import (
    estimate_tokens,
    get_token_estimator,
    set_token_estimator,
)

logger = logging.getLogger(__name__)

__all__ = [
    "configure_chunk_tokenizer",
    "make_hf_token_estimator",
    "CL100K",
    "MODEL",
]

CL100K = "cl100k"
MODEL = "model"
CHOICES = (CL100K, MODEL)

#: 按模型目录缓存分词器，避免每次构造 DocumentProcessor 都重新加载
_tokenizer_cache: dict[str, Any] = {}


def _load_tokenizer(directory: Path) -> Any:
    """加载并缓存分词器。

    Args:
        directory: 模型目录

    Returns:
        HuggingFace 分词器
    """
    key = str(directory)
    if key not in _tokenizer_cache:
        from transformers import AutoTokenizer

        _tokenizer_cache[key] = AutoTokenizer.from_pretrained(key)
    return _tokenizer_cache[key]


def make_hf_token_estimator(tokenizer: Any) -> Any:
    """把 HuggingFace 分词器包装成估算器。

    Args:
        tokenizer: 任何支持 ``tokenizer(text, padding=False)["input_ids"]`` 的对象

    Returns:
        ``(text) -> int`` 的可调用对象
    """

    def estimator(text: str) -> int:
        if not text:
            return 0
        return len(tokenizer(text, padding=False)["input_ids"])

    return estimator


def configure_chunk_tokenizer(
    mode: str | None = None,
    model_path: str | None = None,
) -> str:
    """配置分块用的 token 估算器。

    Args:
        mode: ``"cl100k"``（tiktoken，无模型依赖）或 ``"model"``（模型自带分词器）。
            ``None`` 时读 ``EMBEDDING_TOKEN_ESTIMATOR``，再默认取 ``"model"``。
        model_path: 覆盖模型目录；``None`` 时用当前后端配置

    Returns:
        实际生效的模式（``"cl100k"`` / ``"model"``）；加载失败时回落为 ``"cl100k"``

    Raises:
        ValueError: ``mode`` 取值非法
    """
    import os

    resolved = (mode or os.getenv("EMBEDDING_TOKEN_ESTIMATOR") or MODEL).strip().lower()
    if resolved not in CHOICES:
        raise ValueError(
            f"EMBEDDING_TOKEN_ESTIMATOR 必须是 {CHOICES} 之一，收到 {resolved!r}"
        )

    if resolved == CL100K:
        set_token_estimator(None)
        return CL100K

    directory = Path(model_path or get_backend().model_path)
    if not (directory / "tokenizer.json").is_file():
        logger.warning(
            "模型目录 %s 下没有 tokenizer.json，分块计数回落到 tiktoken cl100k",
            directory,
        )
        set_token_estimator(None)
        return CL100K

    try:
        tokenizer = _load_tokenizer(directory)
    except Exception as exc:  # noqa: BLE001 - 估算器属优化项，失败不阻断
        logger.warning("加载 %s 的分词器失败，分块计数回落到 cl100k: %s", directory, exc)
        set_token_estimator(None)
        return CL100K

    set_token_estimator(make_hf_token_estimator(tokenizer))
    return MODEL


__all__ += ["estimate_tokens", "get_token_estimator"]
