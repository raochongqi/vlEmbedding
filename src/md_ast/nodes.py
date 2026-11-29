"""AST节点类定义

定义文档树的节点类型，支持层级结构、面包屑路径和上下文重叠。
"""

from dataclasses import dataclass, field
from typing import Optional, List, Iterator, Any
from uuid import uuid4


def line_to_char_offset(text: str, line_number: int) -> int:
    """将行号（0-indexed）转换为原文本中的字符索引"""
    lines = text.split('\n')
    if line_number <= 0:
        return 0
    if line_number >= len(lines):
        return len(text)
    offset = 0
    for i in range(line_number):
        offset += len(lines[i]) + 1  # +1 for newline
    return offset


@dataclass
class NodeLocation:
    """节点位置索引 - 用于快速定位

    Attributes:
        file_id: 文件ID
        node_id: 节点ID
        start_offset: 在原始Markdown中的字符起始偏移
        end_offset: 在原始Markdown中的字符结束偏移
        depth: 节点深度
    """
    file_id: str
    node_id: str
    start_offset: int
    end_offset: int
    depth: int = 0


@dataclass
class BaseNode:
    """节点基类

    所有节点的基类，提供树结构、面包屑路径和上下文重叠功能。

    Attributes:
        node_id: 节点唯一标识
        parent: 父节点引用
        children: 子节点列表
        location: 节点位置信息
        overlap_prefix: 前一个兄弟叶子的后100字符
        overlap_suffix: 后一个兄弟叶子的前100字符
    """
    node_id: str = field(default_factory=lambda: str(uuid4()))
    parent: Optional['BaseNode'] = None
    children: List['BaseNode'] = field(default_factory=list)
    location: Optional[NodeLocation] = None

    overlap_prefix: str = ""
    overlap_suffix: str = ""

    @property
    def breadcrumb(self) -> str:
        """面包屑路径

        Returns:
            从根节点到当前节点的标题路径，用 ' > ' 连接
        """
        path = []
        node = self
        while node.parent:
            if hasattr(node, 'title') and node.title:
                path.insert(0, node.title)
            node = node.parent
        return " > ".join(path)

    @property
    def depth(self) -> int:
        """节点深度

        Returns:
            节点在树中的深度
        """
        return self.location.depth if self.location else 0

    def add_child(self, child: 'BaseNode') -> None:
        """添加子节点

        Args:
            child: 子节点
        """
        child.parent = self
        self.children.append(child)

    def flatten(self) -> List['BaseNode']:
        """展开所有叶子节点

        ParagraphNode 如果没有子节点则跳过（空标题容器），
        标题信息已通过 breadcrumb 保留在子节点上。

        Returns:
            所有叶子节点的列表
        """
        if not self.children:
            # 空的 ParagraphNode 不是实际内容，跳过
            if isinstance(self, ParagraphNode):
                return []
            return [self]
        result = []
        for child in self.children:
            result.extend(child.flatten())
        return result

    def find_previous_leaf(self) -> Optional['BaseNode']:
        """查找前一个叶子节点

        Returns:
            前一个叶子节点，如果不存在则返回None
        """
        if not self.parent:
            return None

        siblings = self.parent.children
        idx = siblings.index(self)

        if idx == 0:
            return self.parent.find_previous_leaf()

        prev_sibling = siblings[idx - 1]
        return prev_sibling._find_last_leaf()

    def _find_last_leaf(self) -> 'BaseNode':
        """找到该子树的最后一个叶子

        Returns:
            子树的最后一个叶子节点
        """
        if not self.children:
            return self
        return self.children[-1]._find_last_leaf()

    def find_next_leaf(self) -> Optional['BaseNode']:
        """查找后一个叶子节点

        Returns:
            后一个叶子节点，如果不存在则返回None
        """
        if not self.parent:
            return None

        siblings = self.parent.children
        idx = siblings.index(self)

        if idx == len(siblings) - 1:
            return self.parent.find_next_leaf()

        next_sibling = siblings[idx + 1]
        return next_sibling._find_first_leaf()

    def _find_first_leaf(self) -> 'BaseNode':
        """找到该子树的第一个叶子

        Returns:
            子树的第一个叶子节点
        """
        if not self.children:
            return self
        return self.children[0]._find_first_leaf()

    def to_chunk_dict(self) -> dict[str, Any]:
        """转换为可存储的字典

        Returns:
            包含节点信息的字典
        """
        return {
            'node_id': self.node_id,
            'breadcrumb': self.breadcrumb,
            'depth': self.depth,
            'overlap_prefix': self.overlap_prefix,
            'overlap_suffix': self.overlap_suffix,
            'location': {
                'file_id': self.location.file_id,
                'start_offset': self.location.start_offset,
                'end_offset': self.location.end_offset,
            } if self.location else None,
        }

    def __iter__(self) -> Iterator['BaseNode']:
        """实现迭代器协议

        Yields:
            所有子节点（包括自己）
        """
        yield self
        for child in self.children:
            yield from child


@dataclass
class ParagraphNode(BaseNode):
    """段落容器节点 - 对应标题

    作为容器节点，用于组织文档的层级结构。

    Attributes:
        title: 标题文本
        level: 标题级别 (1-6)
    """
    title: str = ""
    level: int = 0

    def to_chunk_dict(self) -> dict[str, Any]:
        """转换为可存储的字典

        Returns:
            包含段落节点信息的字典
        """
        base = super().to_chunk_dict()
        base.update({
            'node_type': 'paragraph',
            'title': self.title,
            'level': self.level,
        })
        return base


@dataclass
class TextNode(BaseNode):
    """文本叶子节点

    存储实际的文本内容。

    Attributes:
        content: 文本内容
    """
    content: str = ""

    @property
    def content_length(self) -> int:
        """内容长度

        Returns:
            文本内容的字符长度
        """
        return len(self.content)

    def to_chunk_dict(self) -> dict[str, Any]:
        """转换为可存储的字典

        Returns:
            包含文本节点信息的字典
        """
        base = super().to_chunk_dict()
        base.update({
            'node_type': 'text',
            'content_length': self.content_length,
        })
        return base


@dataclass
class TableNode(BaseNode):
    """表格叶子节点

    存储表格数据，支持智能分割。

    Attributes:
        headers: 表头列表
        rows: 数据行列表
    """
    headers: List[str] = field(default_factory=list)
    rows: List[List[str]] = field(default_factory=list)

    @property
    def content_length(self) -> int:
        """计算表格的字符长度

        Returns:
            表格内容的字符长度
        """
        header_text = " | ".join(self.headers)
        rows_text = "\n".join([" | ".join(row) for row in self.rows])
        return len(header_text + rows_text)

    def to_markdown(self) -> str:
        """转换为Markdown格式

        Returns:
            Markdown格式的表格文本
        """
        if not self.headers:
            return ""

        lines = []
        lines.append("| " + " | ".join(self.headers) + " |")
        lines.append("| " + " | ".join(["---"] * len(self.headers)) + " |")
        for row in self.rows:
            lines.append("| " + " | ".join(row) + " |")

        return "\n".join(lines)

    def to_chunk_dict(self) -> dict[str, Any]:
        """转换为可存储的字典

        Returns:
            包含表格节点信息的字典
        """
        base = super().to_chunk_dict()
        base.update({
            'node_type': 'table',
            'headers': self.headers,
            'row_count': len(self.rows),
        })
        return base


@dataclass
class ImageNode(BaseNode):
    """图片叶子节点

    存储图片信息和元数据。

    Attributes:
        image_path: 图片路径或URL
        alt_text: 替代文本
        caption: 图片说明（可后期生成）
        width: 图片宽度
        height: 图片高度
    """
    image_path: str = ""
    alt_text: str = ""
    caption: str = ""
    width: int = 0
    height: int = 0

    def to_chunk_dict(self) -> dict[str, Any]:
        """转换为可存储的字典

        Returns:
            包含图片节点信息的字典
        """
        base = super().to_chunk_dict()
        base.update({
            'node_type': 'image',
            'image_path': self.image_path,
            'alt_text': self.alt_text,
            'caption': self.caption,
            'width': self.width,
            'height': self.height,
        })
        return base
