"""
vlEmbedding：多模态文档嵌入、存储与检索。

嵌入后端为 EmbeddingGemma 2（ONNX int8，纯 CPU）。

核心组件：
- FileTransformer: 文件转换为 Markdown
- DocumentProcessor: 统一文档处理入口
- Embedder: 嵌入模型管理器，支持上下文增强嵌入
- VectorStoreV2: 向量存储，配合 MarkdownDocumentStore 实现索引切片
- ContextRetriever: 两阶段检索器，提高检索精度
- MarkdownDocumentStore: 文档压缩存储（SQLite + zlib）

数据类：
- ProcessResult: 文档处理结果
- SearchResultV2: 搜索结果，支持切片获取
- EnhancedSearchResult: 增强搜索结果
- RetrievalConfig: 检索配置
- NodeChunk: 节点块，包含字符偏移量

AST 节点：
- RootNode: 根节点
- TextNode: 文本节点
- TableNode: 表格节点
- ImageNode: 图片节点
"""

from .utils import (
    convert_to_webp,
    get_image_dimensions,
    infer_image_type,
    base64_to_pil_image,
    pil_image_to_base64,
)
from .file_transform import (
    FileTransformer,
    FileMeta,
    SupportedFileType,
)
from .md_ast.nodes import (
    BaseNode,
    ParagraphNode,
    TextNode,
    TableNode,
    ImageNode,
    NodeLocation,
)
from .md_ast.parser import MarkdownASTParser
from .document_processor import DocumentProcessor, ProcessResult
from .embedder import Embedder
from .vector_store_v2 import VectorStoreV2, SearchResultV2
from .retriever import ContextRetriever, EnhancedSearchResult, RetrievalConfig
from .db import (
    NodeChunk,
    MarkdownDocumentStore,
    DocumentMetadata,
    DocumentRecord,
)

__all__ = [
    # 工具函数
    "convert_to_webp",
    "get_image_dimensions",
    "infer_image_type",
    "base64_to_pil_image",
    "pil_image_to_base64",
    # 文件转换
    "FileTransformer",
    "FileMeta",
    "SupportedFileType",
    # AST 节点
    "BaseNode",
    "ParagraphNode",
    "TextNode",
    "TableNode",
    "ImageNode",
    "NodeLocation",
    "MarkdownASTParser",
    # 文档处理
    "DocumentProcessor",
    "ProcessResult",
    # 嵌入
    "Embedder",
    # 向量存储
    "VectorStoreV2",
    "SearchResultV2",
    # 检索
    "ContextRetriever",
    "EnhancedSearchResult",
    "RetrievalConfig",
    # 文档存储
    "NodeChunk",
    "MarkdownDocumentStore",
    "DocumentMetadata",
    "DocumentRecord",
]
