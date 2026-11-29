"""数据库模块类型定义"""
from dataclasses import dataclass, field
from typing import Any, Literal
from uuid import uuid4
from datetime import datetime

type NodeType = Literal["text", "table", "image", "paragraph"]
type BlockType = Literal["text", "table", "image", "mixed"]


@dataclass
class NodeChunk:
    """节点块数据类（用于向量存储）
    
    包含节点的所有信息，包括字符偏移量。
    
    Attributes:
        node_id: 节点唯一标识
        file_id: 所属文件ID
        char_start: 字符起始偏移
        char_end: 字符结束偏移
        node_type: 节点类型 (text/table/image)
        breadcrumb: 面包屑路径
        depth: 节点深度
        heading_path: 标题路径列表
        block_index: 块索引
        total_blocks: 总块数
        block_type: 块类型 (text/table/image/mixed)
        importance_score: 重要性分数
        images: 图片信息列表
        overlap_prefix: 前文重叠
        overlap_suffix: 后文重叠
        generate_time: 生成时间
    """
    node_id: str = field(default_factory=lambda: str(uuid4()))
    file_id: str = ""
    char_start: int = 0
    char_end: int = 0
    node_type: NodeType = "text"
    breadcrumb: str = ""
    depth: int = 0
    heading_path: list[str] = field(default_factory=list)
    block_index: int = 0
    total_blocks: int = 1
    block_type: BlockType = "text"
    importance_score: float = 1.0
    images: list[dict[str, Any]] = field(default_factory=list)
    overlap_prefix: str = ""
    overlap_suffix: str = ""
    generate_time: str = field(
        default_factory=lambda: datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    )
    
    def to_payload(self) -> dict[str, Any]:
        """生成 Qdrant payload

        node_id 不写入 payload（已作为 Qdrant point ID）。
        images 只保留元数据（alt_text/caption/width/height），
        图片 base64 数据通过 doc_store 切片获取。

        Returns:
            可存储在 Qdrant 的 payload 字典
        """
        payload_images = []
        for img in self.images:
            meta = {
                "alt_text": img.get("alt_text", ""),
                "caption": img.get("caption", ""),
                "width": img.get("width", 0),
                "height": img.get("height", 0),
            }
            payload_images.append(meta)

        return {
            "file_id": self.file_id,
            "char_start": self.char_start,
            "char_end": self.char_end,
            "node_type": self.node_type,
            "breadcrumb": self.breadcrumb,
            "depth": self.depth,
            "heading_path": self.heading_path,
            "block_index": self.block_index,
            "total_blocks": self.total_blocks,
            "block_type": self.block_type,
            "importance_score": self.importance_score,
            "images": payload_images,
            "overlap_prefix": self.overlap_prefix,
            "overlap_suffix": self.overlap_suffix,
            "generate_time": self.generate_time,
        }
    
    @classmethod
    def from_payload(cls, payload: dict[str, Any], node_id: str = "") -> "NodeChunk":
        """从 Qdrant payload 创建实例

        Args:
            payload: Qdrant 返回的 payload 字典
            node_id: 节点 ID（从 Qdrant point ID 获取）

        Returns:
            NodeChunk 实例
        """
        return cls(
            node_id=node_id or payload.get("node_id", str(uuid4())),
            file_id=payload.get("file_id", ""),
            char_start=payload.get("char_start", 0),
            char_end=payload.get("char_end", 0),
            node_type=payload.get("node_type", "text"),
            breadcrumb=payload.get("breadcrumb", ""),
            depth=payload.get("depth", 0),
            heading_path=payload.get("heading_path", []),
            block_index=payload.get("block_index", 0),
            total_blocks=payload.get("total_blocks", 1),
            block_type=payload.get("block_type", "text"),
            importance_score=payload.get("importance_score", 1.0),
            images=payload.get("images", []),
            overlap_prefix=payload.get("overlap_prefix", ""),
            overlap_suffix=payload.get("overlap_suffix", ""),
            generate_time=payload.get("generate_time", ""),
        )
    
    @classmethod
    def from_node(
        cls,
        node: Any,
        file_id: str,
        block_index: int = 0,
        total_blocks: int = 1,
    ) -> "NodeChunk":
        """从 AST 节点创建 NodeChunk
        
        Args:
            node: AST 节点 (TextNode/TableNode/ImageNode)
            file_id: 文件 ID
            block_index: 块索引
            total_blocks: 总块数
        
        Returns:
            NodeChunk 实例
        """
        node_type: NodeType = "text"
        images: list[dict[str, Any]] = []
        char_start = 0
        char_end = 0
        
        if hasattr(node, 'location') and node.location:
            char_start = node.location.start_offset
            char_end = node.location.end_offset
        
        class_name = node.__class__.__name__
        if class_name == "TextNode":
            node_type = "text"
        elif class_name == "TableNode":
            node_type = "table"
        elif class_name == "ImageNode":
            node_type = "image"
            image_path = getattr(node, 'image_path', '')
            alt_text = getattr(node, 'alt_text', '')
            caption = getattr(node, 'caption', '')
            width = getattr(node, 'width', 0)
            height = getattr(node, 'height', 0)
            images = [{
                "image_path": image_path,
                "alt_text": alt_text,
                "caption": caption,
                "width": width,
                "height": height,
            }]
        
        breadcrumb = getattr(node, 'breadcrumb', '')
        depth = getattr(node, 'depth', 0)
        overlap_prefix = getattr(node, 'overlap_prefix', '')
        overlap_suffix = getattr(node, 'overlap_suffix', '')
        
        heading_path = []
        if breadcrumb:
            heading_path = [h.strip() for h in breadcrumb.split(' > ') if h.strip()]
        
        block_type: BlockType = "text"
        if node_type == "table":
            block_type = "table"
        elif node_type == "image":
            block_type = "image"
        
        return cls(
            node_id=node.node_id,
            file_id=file_id,
            char_start=char_start,
            char_end=char_end,
            node_type=node_type,
            breadcrumb=breadcrumb,
            depth=depth,
            heading_path=heading_path,
            block_index=block_index,
            total_blocks=total_blocks,
            block_type=block_type,
            importance_score=1.0,
            images=images,
            overlap_prefix=overlap_prefix,
            overlap_suffix=overlap_suffix,
        )
