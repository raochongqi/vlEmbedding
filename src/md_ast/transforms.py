"""节点树变换函数

提供聚合、转换、overlap 计算等独立辅助函数，
从 nodes.py 的方法迁移而来，逻辑更清晰、职责更单一。

**关于 token 估算**：``max_tokens`` 的语义取决于用哪个分词器计数。默认实现是
tiktoken ``cl100k_base``（无模型依赖、最快），但**与模型实际用的分词器不是同一个**——
实测中文下 cl100k 高估约 1.3–1.8 倍，即 ``max_tokens=512`` 实际只产出约 355 个
gemma token。需要让 ``max_tokens`` 名副其实时，用 :func:`set_token_estimator`
换成模型自带的分词器（见 ``src/chunk_tokenizer.py``）。
"""

import io
import base64
import re
from typing import Callable, List

from .nodes import (
    BaseNode,
    ParagraphNode,
    TextNode,
    TableNode,
    ImageNode,
    NodeLocation,
)

# tiktoken 编码缓存，避免重复初始化
_encoding = None

#: 可插拔的 token 估算器；默认走 tiktoken cl100k_base
_TokenEstimator = Callable[[str], int]


def _cl100k_estimator(text: str) -> int:
    """用 tiktoken ``cl100k_base`` 估算 token 数（默认实现）。

    Args:
        text: 待估算的文本

    Returns:
        估算的 token 数
    """
    global _encoding
    try:
        if _encoding is None:
            import tiktoken
            _encoding = tiktoken.get_encoding("cl100k_base")
        return len(_encoding.encode(text))
    except Exception:
        # tiktoken 不可用时的粗略估算
        return max(len(text) // 4, 1)


_token_estimator: _TokenEstimator = _cl100k_estimator


def set_token_estimator(estimator: _TokenEstimator | None) -> None:
    """安装自定义 token 估算器。

    Args:
        estimator: ``(text) -> int`` 的可调用对象；传 ``None`` 恢复默认的
            tiktoken ``cl100k_base``。
    """
    global _token_estimator
    _token_estimator = estimator or _cl100k_estimator


def get_token_estimator() -> _TokenEstimator:
    """返回当前生效的 token 估算器（便于测试与诊断）。"""
    return _token_estimator


def estimate_tokens(text: str) -> int:
    """估算文本的 token 数（走当前生效的估算器）。

    Args:
        text: 待估算的文本

    Returns:
        估算的 token 数
    """
    return _token_estimator(text)


def estimate_node_tokens(node: BaseNode) -> int:
    """估算节点的 token 数

    Args:
        node: 节点

    Returns:
        估算的 token 数
    """
    if isinstance(node, TextNode):
        return estimate_tokens(node.content)
    elif isinstance(node, TableNode):
        return estimate_tokens(node.to_markdown())
    elif isinstance(node, ImageNode):
        return 50
    else:
        # 容器节点：递归求和
        return sum(estimate_node_tokens(child) for child in node.children)


def can_merge(node1: BaseNode, node2: BaseNode) -> bool:
    """判断两个节点是否可以合并

    只有同为 TextNode 且父节点相同的叶子节点才能合并。

    Args:
        node1: 第一个节点
        node2: 第二个节点

    Returns:
        是否可以合并
    """
    if isinstance(node1, ParagraphNode) or isinstance(node2, ParagraphNode):
        return False

    if not isinstance(node1, TextNode) or not isinstance(node2, TextNode):
        return False

    if node1.parent != node2.parent:
        return False

    return True


def merge_two_nodes(node1: BaseNode, node2: BaseNode) -> BaseNode:
    """合并两个节点

    将两个 TextNode 合并为一个，内容用双换行拼接。

    Args:
        node1: 第一个节点
        node2: 第二个节点

    Returns:
        合并后的节点
    """
    if isinstance(node1, TextNode) and isinstance(node2, TextNode):
        merged = TextNode(
            content=node1.content + "\n\n" + node2.content,
            parent=node1.parent,
            overlap_prefix=node1.overlap_prefix,
            overlap_suffix=node2.overlap_suffix,
        )

        # 合并 location：start_offset 取 node1，end_offset 取 node2
        if node1.location and node2.location:
            merged.location = NodeLocation(
                file_id=node1.location.file_id,
                node_id=merged.node_id,
                start_offset=node1.location.start_offset,
                end_offset=node2.location.end_offset,
                depth=node1.location.depth,
            )
        elif node1.location:
            merged.location = node1.location

        return merged

    return node1


def merge_nodes_to_text(nodes: List[BaseNode]) -> TextNode:
    """将多个节点合并为一个 TextNode

    将 TextNode、TableNode 等节点的内容用双换行拼接。

    Args:
        nodes: 要合并的节点列表

    Returns:
        合并后的 TextNode
    """
    parts = []
    for node in nodes:
        if isinstance(node, TextNode):
            parts.append(node.content)
        elif isinstance(node, TableNode):
            parts.append(node.to_markdown())
        else:
            # 其他类型尝试获取文本
            if hasattr(node, 'content') and node.content:
                parts.append(node.content)

    merged_content = "\n\n".join(parts)

    # 取第一个节点的 parent 和 location 信息
    first = nodes[0]
    last = nodes[-1]

    merged = TextNode(
        content=merged_content,
        parent=first.parent,
        overlap_prefix=first.overlap_prefix if hasattr(first, 'overlap_prefix') else "",
        overlap_suffix=last.overlap_suffix if hasattr(last, 'overlap_suffix') else "",
    )

    # 合并 location
    if first.location and last.location:
        merged.location = NodeLocation(
            file_id=first.location.file_id,
            node_id=merged.node_id,
            start_offset=first.location.start_offset,
            end_offset=last.location.end_offset,
            depth=first.location.depth,
        )
    elif first.location:
        merged.location = first.location

    return merged


def flatten_merge(children: List[BaseNode], max_tokens: int) -> List[BaseNode]:
    """扁平合并：将连续的可合并叶子节点组合扁平化为单个 TextNode

    扫描子节点列表，找到连续的、不含 ImageNode 的节点组，
    如果该组总 token 不超过 max_tokens，则合并为一个 TextNode。

    Args:
        children: 子节点列表
        max_tokens: 最大token数

    Returns:
        合并后的子节点列表
    """
    if not children:
        return children

    result = []
    i = 0

    while i < len(children):
        # 尝试从当前位置开始收集可扁平合并的节点组
        group = []
        group_tokens = 0
        j = i

        while j < len(children):
            node = children[j]
            # ImageNode 和 ParagraphNode(容器) 不能参与扁平合并
            if isinstance(node, ImageNode):
                break
            if isinstance(node, ParagraphNode) and node.children:
                break

            node_tokens = estimate_node_tokens(node)
            if group_tokens + node_tokens > max_tokens and group:
                # 加入该节点会超限，停止收集
                break

            group.append(node)
            group_tokens += node_tokens
            j += 1

        # 如果组内有多个节点，扁平合并为一个 TextNode
        if len(group) >= 2:
            merged = merge_nodes_to_text(group)
            result.append(merged)
            i = j
        else:
            result.append(children[i])
            i += 1

    return result


def merge_toward_max(children: List[BaseNode], max_tokens: int) -> List[BaseNode]:
    """合并子节点，总是尝试将当前节点与下一个兼容节点合并

    只要合并后的 token 数不超过 max_tokens，就持续合并相邻兼容节点。

    Args:
        children: 子节点列表
        max_tokens: 最大token数

    Returns:
        合并后的子节点列表
    """
    if not children:
        return children

    result = children.copy()
    merged = True

    while merged:
        merged = False
        new_result = []
        i = 0

        while i < len(result):
            current = result[i]

            if (i + 1 < len(result) and
                can_merge(current, result[i + 1])):

                merged_estimate = estimate_node_tokens(current) + estimate_node_tokens(result[i + 1])

                if merged_estimate <= max_tokens:
                    merged_node = merge_two_nodes(current, result[i + 1])
                    new_result.append(merged_node)
                    i += 2
                    merged = True
                else:
                    new_result.append(current)
                    i += 1
            else:
                new_result.append(current)
                i += 1

        result = new_result

    return result


def aggregate_tree(root: BaseNode, max_tokens: int = 512) -> BaseNode:
    """聚合节点树（递归合并零散的小节点）

    递归聚合子节点后，先 flatten_merge（组合扁平化），
    再 merge_toward_max（合并相邻同类型 TextNode）。

    Args:
        root: 根节点
        max_tokens: 最大token数限制

    Returns:
        聚合后的节点
    """
    if not root.children:
        return root

    # 步骤1：递归聚合子节点
    for child in root.children:
        aggregate_tree(child, max_tokens)

    # 步骤2：flatten_merge — 将可合并的子节点组合扁平化为单个 TextNode
    merged_children = flatten_merge(root.children, max_tokens)

    # 步骤3：merge_toward_max — 合并相邻同类型 TextNode
    merged_children = merge_toward_max(merged_children, max_tokens)

    root.children = merged_children
    for child in merged_children:
        child.parent = root

    return root


def _split_content(content: str) -> List[str]:
    """分割文本内容（分割后合并小片段）

    按照段落→句子→符号的优先级分割，然后合并小片段。

    Args:
        content: 文本内容

    Returns:
        分割后的内容列表
    """
    min_chars = 100  # 最小片段长度

    paragraphs = re.split(r'\n\s*\n', content)
    if len(paragraphs) > 1:
        parts = [p.strip() for p in paragraphs if p.strip()]
        return _merge_small_parts(parts, min_chars)

    sentences = re.split(r'([。！？\n])', content)
    if len(sentences) > 2:
        result = []
        for i in range(0, len(sentences) - 1, 2):
            sentence = sentences[i] + (sentences[i+1] if i+1 < len(sentences) else '')
            if sentence.strip():
                result.append(sentence.strip())
        if len(result) > 1:
            return _merge_small_parts(result, min_chars)

    clauses = re.split(r'([，；,;])', content)
    if len(clauses) > 2:
        result = []
        for i in range(0, len(clauses) - 1, 2):
            clause = clauses[i] + (clauses[i+1] if i+1 < len(clauses) else '')
            if clause.strip():
                result.append(clause.strip())
        if len(result) > 1:
            return _merge_small_parts(result, min_chars)

    max_chars = 512 * 2
    if len(content) > max_chars:
        chunks = []
        for i in range(0, len(content), max_chars):
            chunks.append(content[i:i+max_chars])
        return chunks

    return [content]


def _merge_small_parts(parts: List[str], min_chars: int) -> List[str]:
    """合并小的片段

    Args:
        parts: 分割后的片段列表
        min_chars: 最小片段长度

    Returns:
        合并后的片段列表
    """
    if not parts:
        return parts

    result = []
    current = parts[0]

    for i in range(1, len(parts)):
        next_part = parts[i]

        if len(current) < min_chars:
            current = current + next_part
        else:
            result.append(current)
            current = next_part

    if current:
        result.append(current)

    return result


def split_text_node(node: TextNode, max_tokens: int = 512) -> BaseNode:
    """分割超长文本节点

    如果文本 token 数超过 max_tokens，按段落/句子/符号优先级分割，
    返回 ParagraphNode 容器包含多个子 TextNode。

    Args:
        node: 文本节点
        max_tokens: 最大token数限制

    Returns:
        如果超长返回 ParagraphNode 容器，否则返回原节点
    """
    estimated_tokens = estimate_tokens(node.content)

    if estimated_tokens <= max_tokens:
        return node

    split_parts = _split_content(node.content)

    if len(split_parts) == 1:
        return node

    container = ParagraphNode(
        title="",
        level=node.depth,
        parent=node.parent,
        location=node.location
    )

    offset = 0
    for i, part in enumerate(split_parts):
        # 计算片段在原内容中的字符偏移
        pos = node.content.find(part, offset)
        if pos == -1:
            pos = offset  # fallback
        offset = pos + len(part)

        child_node = TextNode(
            content=part,
            parent=container,
        )

        if node.location:
            child_node.location = NodeLocation(
                file_id=node.location.file_id,
                node_id=child_node.node_id,
                start_offset=node.location.start_offset + pos,
                end_offset=node.location.start_offset + pos + len(part),
                depth=node.depth,
            )

        container.add_child(child_node)

    return container


def split_table_node(node: TableNode, max_tokens: int = 512) -> BaseNode:
    """分割超长表格节点

    如果表格 token 数超过 max_tokens，按行分割为多个子 TableNode，
    返回 ParagraphNode 容器。

    Args:
        node: 表格节点
        max_tokens: 最大token数限制

    Returns:
        如果超长返回 ParagraphNode 容器，否则返回原节点
    """
    estimated_tokens = estimate_tokens(node.to_markdown())

    if estimated_tokens <= max_tokens:
        return node

    if not node.rows:
        return node

    header_tokens = estimate_tokens(" | ".join(node.headers))
    available_tokens = max_tokens - header_tokens - 10

    sample_row = node.rows[0] if node.rows else []
    row_tokens = estimate_tokens(" | ".join(sample_row))
    rows_per_chunk = max(1, available_tokens // max(row_tokens, 1))

    if rows_per_chunk >= len(node.rows):
        return node

    container = ParagraphNode(
        title="",
        level=node.depth,
        parent=node.parent,
        location=node.location
    )

    for i in range(0, len(node.rows), rows_per_chunk):
        chunk_rows = node.rows[i:i + rows_per_chunk]
        child_table = TableNode(
            headers=node.headers.copy(),
            rows=chunk_rows,
            parent=container,
        )

        if node.location:
            child_table.location = NodeLocation(
                file_id=node.location.file_id,
                node_id=child_table.node_id,
                start_offset=node.location.start_offset,
                end_offset=node.location.end_offset,
                depth=node.depth,
            )

        container.add_child(child_table)

    return container


def compress_image_node(node: ImageNode, quality: int = 90) -> ImageNode:
    """压缩图片节点（base64 图片压缩为 WebP 格式）

    Args:
        node: 图片节点
        quality: WebP 压缩质量 (1-100)

    Returns:
        压缩后的 ImageNode（原地修改并返回）
    """
    if not node.image_path.startswith('data:image/'):
        return node

    try:
        from PIL import Image

        mime_match = re.match(r'data:image/([^;]+);base64,(.+)', node.image_path)
        if not mime_match:
            return node

        base64_data = mime_match.group(2)

        image_bytes = base64.b64decode(base64_data)
        pil_image = Image.open(io.BytesIO(image_bytes))

        if pil_image.mode in ("RGBA", "P"):
            pil_image_converted = pil_image.convert("RGBA")
        elif pil_image.mode != "RGB":
            pil_image_converted = pil_image.convert("RGB")
        else:
            pil_image_converted = pil_image

        output_buffer = io.BytesIO()
        pil_image_converted.save(output_buffer, format="WEBP", quality=quality)
        webp_base64 = base64.b64encode(output_buffer.getvalue()).decode("utf-8")

        node.image_path = f"data:image/webp;base64,{webp_base64}"
        node.width, node.height = pil_image.size

    except Exception:
        pass

    return node


def convert_tree(root: BaseNode, max_tokens: int = 512, image_quality: int = 90) -> None:
    """转换节点树（原地修改）

    递归转换子节点：
    - TextNode: 如果超长，分割为 ParagraphNode 容器
    - TableNode: 如果超长，按行分割为 ParagraphNode 容器
    - ImageNode: 压缩 base64 图片为 WebP

    转换后如果节点变为容器，替换父节点 children 中的对应项。

    Args:
        root: 根节点
        max_tokens: 最大token数限制
        image_quality: WebP 压缩质量
    """
    # 先递归转换子节点
    for child in list(root.children):
        convert_tree(child, max_tokens, image_quality)

    # 对当前节点的子节点逐一转换，如果变为容器则替换
    new_children = []
    for child in root.children:
        if isinstance(child, TextNode):
            result = split_text_node(child, max_tokens)
            if result is not child:
                # 节点变为容器，用容器的子节点替换
                new_children.extend(result.children)
            else:
                new_children.append(child)
        elif isinstance(child, TableNode):
            result = split_table_node(child, max_tokens)
            if result is not child:
                new_children.extend(result.children)
            else:
                new_children.append(child)
        elif isinstance(child, ImageNode):
            compress_image_node(child, image_quality)
            new_children.append(child)
        else:
            new_children.append(child)

    root.children = new_children
    for child in new_children:
        child.parent = root


def get_safe_overlap_text(node: BaseNode, suffix: bool = False) -> str:
    """获取节点的安全 overlap 文本，避免截断 base64 图片

    Args:
        node: 节点
        suffix: True 表示取后 100 字符，False 表示取前 100 字符

    Returns:
        安全的 overlap 文本
    """
    if isinstance(node, ImageNode):
        return f"[图片: {node.alt_text or 'image'}]"

    if isinstance(node, TextNode):
        content = node.content

        # 检测并替换 base64 图片数据
        if 'data:image/' in content and ';base64,' in content:
            base64_pattern = r'!\[([^\]]*)\]\(data:image/[^;]+;base64,[A-Za-z0-9+/=]+\)'
            content = re.sub(base64_pattern, r'[图片: \1]', content)

        if suffix:
            return content[-100:] if len(content) > 100 else content
        else:
            return content[:100] if len(content) > 100 else content

    return ""


def compute_overlaps(leaf_nodes: List[BaseNode]) -> None:
    """计算叶子节点列表的前后 overlap

    对于每个叶子节点：
    - overlap_prefix = 前一个叶子节点的文本内容末尾 100 字符
    - overlap_suffix = 后一个叶子节点的文本内容开头 100 字符

    对于 ImageNode，使用 `[图片: {alt_text}]` 作为 overlap 文本。
    对于包含 base64 图片的 TextNode，先将 base64 替换为占位符再截取。

    Args:
        leaf_nodes: 叶子节点列表（原地修改 overlap_prefix/overlap_suffix）
    """
    for i, node in enumerate(leaf_nodes):
        if i > 0:
            prev_node = leaf_nodes[i - 1]
            node.overlap_prefix = get_safe_overlap_text(prev_node, suffix=True)

        if i < len(leaf_nodes) - 1:
            next_node = leaf_nodes[i + 1]
            node.overlap_suffix = get_safe_overlap_text(next_node, suffix=False)
