"""可插拔重排序（rerank）接口

背景
----
原仓库携带的 ``qwen3_vl_reranker.py`` 依赖 **bitsandbytes 4bit 量化 + CUDA**
（``BitsAndBytesConfig(load_in_4bit=True)`` 与 ``torch.device("cuda" if ...)``），
且模型本体是 Qwen3-VL-Reranker-2B（约 4GB 权重）。本项目的目标设备是
**纯 CPU 边缘设备**，该实现无法落地，因此已移除。

本模块只保留**接口与装配点**，不引入任何新的重量级依赖（不 import torch /
transformers），默认实现为 ``NoOpReranker``——即检索行为与接入前**完全一致**。

后续若要接入重排，建议选择 CPU 友好的方案，例如：

* ``bge-reranker-base`` / ``bge-reranker-v2-m3`` 的 ONNX int8 版本，
  经 ``onnxruntime`` 走 ``CPUExecutionProvider``（与本项目嵌入器同一条技术路线）；
* 纯词法方案（BM25 / ``rank_bm25``）作为零模型成本的补充信号。

接入方式：实现 ``Reranker`` 协议后交给 ``set_reranker()``，
或在构造 ``ContextRetriever`` 时通过 ``reranker=`` 注入。
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from typing import Protocol, runtime_checkable

logger = logging.getLogger(__name__)


@runtime_checkable
class Reranker(Protocol):
    """重排序器协议

    实现者只需提供 ``name`` 与 ``rerank`` 两个成员。

    约定：
        * ``rerank`` 返回的分数**越高表示越相关**；
        * 建议返回 ``[0, 1]`` 区间内的值，但检索器会做 min-max 归一化，
          因此返回原始 logits 也能正确工作；
        * 返回列表长度必须与 ``documents`` 一致，否则该次重排被忽略
          （只记 warning，不抛异常，保证检索链路可用）。
    """

    @property
    def name(self) -> str:
        """重排序器标识，用于日志与结果标注。"""
        ...

    def rerank(self, query: str, documents: Sequence[str]) -> list[float]:
        """为每个候选文档打分。

        Args:
            query: 查询文本
            documents: 候选文档文本列表

        Returns:
            与 ``documents`` 等长的相关性分数列表
        """
        ...


class NoOpReranker:
    """默认实现：不重排

    显式表达"当前未接入重排模型"，使调用方无需到处判断 ``None``。
    """

    name = "none"

    def rerank(self, query: str, documents: Sequence[str]) -> list[float]:
        return [0.0] * len(documents)


class CallableReranker:
    """把普通函数适配成 ``Reranker``

    便于在没有专用类的情况下快速接入（也方便测试）。

    Args:
        fn: ``(query, documents) -> list[float]``
        name: 标识名
    """

    def __init__(
        self,
        fn: Callable[[str, Sequence[str]], list[float]],
        name: str = "callable",
    ) -> None:
        self._fn = fn
        self._name = name

    @property
    def name(self) -> str:
        return self._name

    def rerank(self, query: str, documents: Sequence[str]) -> list[float]:
        return self._fn(query, documents)


# --------------------------------------------------------------------------- #
# 装配点：进程级默认重排序器
# --------------------------------------------------------------------------- #

_default_reranker: Reranker = NoOpReranker()


def get_reranker() -> Reranker:
    """获取进程级默认重排序器（默认 ``NoOpReranker``）。"""
    return _default_reranker


def set_reranker(reranker: Reranker | None) -> None:
    """设置进程级默认重排序器。

    ``ContextRetriever`` 未显式传入 ``reranker`` 时会取这里的值。

    Args:
        reranker: 重排序器实例；传 ``None`` 恢复为不重排。
    """
    global _default_reranker
    if reranker is None:
        _default_reranker = NoOpReranker()
    else:
        _default_reranker = reranker
    logger.info("默认重排序器已设置为: %s", _default_reranker.name)


__all__ = [
    "Reranker",
    "NoOpReranker",
    "CallableReranker",
    "get_reranker",
    "set_reranker",
]
