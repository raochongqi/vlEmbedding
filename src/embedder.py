"""嵌入管理器（EmbeddingGemma 2 / ONNX int8，纯 CPU）。

在底层模型封装（``src/embedding_gemma2.py``）之上提供三件事：

1. **批量编码**：按 ``batch_size`` 分批，避免一次性把整篇文档塞进模型。
2. **上下文增强**：把标题路径（breadcrumb）、块类型提示、前后文重叠片段
   织进待嵌入文本，让一个块也能带上它在文档里的位置信息。
3. **查询侧前缀**：套用官方任务前缀（``task: search result | query:``），
   与入库侧的 ``title: ... | text: ...`` 对称。

历史说明：本模块原先还支持 Qwen3-VL-Embedding-2B（惰性 import torch）。
为边缘/容器目标（无 GPU、arm64）已整体移除。
"""

from __future__ import annotations

import base64
import io
import logging
from dataclasses import replace
from typing import Any, Generator, Sequence

from PIL import Image

from .config import BackendConfig, get_backend, get_ort_threads

logger = logging.getLogger(__name__)

__all__ = ["Embedder"]


class Embedder:
    """嵌入管理器。

    Attributes:
        config: 当前后端配置
        batch_size: 批大小
        model: 底层模型封装（``EmbeddingGemma2Embedder``）
    """

    def __init__(
        self,
        model_name_or_path: str | None = None,
        *,
        backend: str | None = None,
        batch_size: int = 16,
        max_soft_tokens: int | None = None,
    ) -> None:
        """初始化（会立即载入模型，首次约 2.5s）。

        Args:
            model_name_or_path: 覆盖模型目录；``None`` 时用后端默认值
            backend: 显式指定后端名；``None`` 时读 ``EMBEDDING_BACKEND``
            batch_size: 批大小
            max_soft_tokens: 每张图的视觉 soft token 预算。
                ``None`` 时用 ``EMBEDDING_MAX_SOFT_TOKENS`` 或模型默认值（280）。
        """
        config: BackendConfig = get_backend(backend)
        if model_name_or_path:
            config = replace(config, model_path=model_name_or_path)
        if max_soft_tokens is not None:
            config = replace(config, max_soft_tokens=max_soft_tokens)

        self.config = config
        self.batch_size = batch_size

        from .embedding_gemma2 import EmbeddingGemma2Embedder

        kwargs: dict[str, Any] = {
            "batch_size": batch_size,
            "truncate_dim": config.truncate_dim,
            "intra_op_num_threads": get_ort_threads(),
        }
        if config.max_soft_tokens is not None:
            kwargs["max_soft_tokens"] = config.max_soft_tokens
        self.model = EmbeddingGemma2Embedder(config.model_path, **kwargs)

    # ------------------------------------------------------------------ 属性
    @property
    def backend_name(self) -> str:
        """当前后端名。"""
        return self.config.name

    @property
    def dim(self) -> int:
        """当前后端的输出向量维度。"""
        return self.config.dim

    # ------------------------------------------------------------------ 文档入库
    def embed_nodes(
        self,
        nodes: Sequence[Any],
        include_heading: bool = True,
        include_overlap: bool = True,
    ) -> Generator[list[float], None, None]:
        """为 AST 叶子节点生成上下文增强的嵌入向量。

        按文档顺序分批（**不按长度排序**）：排序能省一点 padding，但会让
        向量与节点的对应关系变得隐晦，收益（约 1.18x）不值得。

        Args:
            nodes: AST 叶子节点（TextNode / TableNode / ImageNode）
            include_heading: 是否融入标题路径（breadcrumb）
            include_overlap: 是否融入前后文重叠片段

        Yields:
            每个节点的嵌入向量（``list[float]``，长度为 ``self.dim``）
        """
        items = [
            self._node_to_item(node, include_heading, include_overlap) for node in nodes
        ]
        for start in range(0, len(items), self.batch_size):
            batch = items[start : start + self.batch_size]
            vectors = self.model.encode(batch, batch_size=self.batch_size)
            for vector in vectors:
                yield [float(value) for value in vector]

    # ------------------------------------------------------------------ 查询
    def from_dict(self, text: str, images: list[Image.Image]) -> list[float]:
        """生成查询向量（套用官方查询前缀）。

        Args:
            text: 查询文本
            images: 查询图片

        Returns:
            查询向量
        """
        from .embedding_gemma2 import QUERY_PREFIX

        item: dict[str, Any] = {"text": QUERY_PREFIX + text, "image": list(images)}
        return [float(value) for value in self.model.encode([item])[0]]

    def embed_query(self, query: str) -> list[float]:
        """嵌入纯文本查询。"""
        return self.from_dict(query, [])

    def close(self) -> None:
        """释放底层资源（关闭 ONNX 会话）。"""
        self.model.close()

    # ------------------------------------------------------------------ 上下文增强
    @staticmethod
    def build_enhanced_text(
        node: Any,
        include_heading: bool = True,
        include_overlap: bool = True,
    ) -> str:
        """构造上下文增强后的待嵌入文本。

        Args:
            node: AST 叶子节点
            include_heading: 是否融入标题路径
            include_overlap: 是否融入前后文重叠

        Returns:
            增强后的文本
        """
        parts: list[str] = []

        if include_heading and node.breadcrumb:
            parts.append(f"[文档位置: {node.breadcrumb}]")

        node_type = node.__class__.__name__
        if node_type == "TableNode":
            parts.append("[表格内容]")
        elif node_type == "ImageNode":
            parts.append("[图片内容]")

        content = Embedder.get_node_text(node)
        if content:
            parts.append(content)

        if include_overlap:
            if node.overlap_prefix:
                parts.append(f"[前文: {node.overlap_prefix[:100]}]")
            if node.overlap_suffix:
                parts.append(f"[后文: {node.overlap_suffix[:100]}]")

        return "\n".join(parts)

    @staticmethod
    def get_node_text(node: Any) -> str:
        """取节点的文本内容。"""
        class_name = node.__class__.__name__
        if class_name == "TextNode":
            return node.content
        if class_name == "TableNode":
            return node.to_markdown()
        if class_name == "ImageNode":
            return node.alt_text or node.caption or ""
        return ""

    @staticmethod
    def get_node_images(node: Any) -> list[Image.Image]:
        """把节点里的内嵌图片还原成 PIL.Image。

        只有 ``ImageNode`` 且 ``image_path`` 是 ``data:image/...;base64,...`` 时才有值。
        """
        if node.__class__.__name__ != "ImageNode":
            return []

        image_path = getattr(node, "image_path", "") or ""
        if not image_path.startswith("data:image/"):
            return []

        try:
            parts = image_path.split(",", 1)
            if len(parts) != 2:
                return []
            return [Image.open(io.BytesIO(base64.b64decode(parts[1])))]
        except Exception:
            logger.warning("节点 %s 的内嵌图片解码失败，已忽略", getattr(node, "node_id", "?"))
            return []

    # ------------------------------------------------------------------ 内部实现
    def _node_to_item(
        self, node: Any, include_heading: bool, include_overlap: bool
    ) -> dict[str, Any]:
        """把 AST 节点转成 EmbeddingGemma 2 的 dict 条目。"""
        from .embedding_gemma2 import format_document

        enhanced = self.build_enhanced_text(node, include_heading, include_overlap)
        return {"text": format_document(enhanced), "image": self.get_node_images(node)}
