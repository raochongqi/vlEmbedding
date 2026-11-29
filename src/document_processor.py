"""统一文档处理入口

封装从文件到节点存储的完整流程。
"""
from dataclasses import dataclass
from typing import Any, Callable
from uuid import uuid4

from .chunk_tokenizer import configure_chunk_tokenizer
from .file_transform import FileTransformer, SupportedFileType
from .md_ast.parser import MarkdownASTParser
from .md_ast.nodes import BaseNode, TextNode, TableNode, ImageNode
from .md_ast.transforms import aggregate_tree, convert_tree, compute_overlaps
from .db.types import NodeChunk


@dataclass
class ProcessResult:
    """文档处理结果

    Attributes:
        file_id: 文件ID
        file_name: 原始文件名
        file_type: 文件类型
        markdown_content: 原始Markdown内容
        nodes: AST节点列表（叶子节点）
        node_chunks: NodeChunk列表（用于向量存储）
    """
    file_id: str
    file_name: str
    file_type: str
    markdown_content: str
    nodes: list[BaseNode]
    node_chunks: list[NodeChunk]


class DocumentProcessor:
    """统一文档处理入口
    
    封装从文件到节点存储的完整流程：
    1. 文件 → Markdown
    2. Markdown → AST 树
    3. AST 树 → 叶子节点列表
    4. 叶子节点 → NodeChunk 列表
    
    Attributes:
        parser: Markdown AST 解析器
    
    Examples:
        processor = DocumentProcessor()
        
        # 处理文档
        result = processor.process(file_content, "document.pdf")
        
        # 存储文档
        processor.store(
            result,
            doc_store=doc_store,
            vector_store=vector_store,
            embedder=embedder,
        )
    """
    
    def __init__(self, token_estimator: str | None = None) -> None:
        """初始化文档处理器

        Args:
            token_estimator: 分块计数用哪种分词器，``"model"``（模型自带，默认）
                或 ``"cl100k"``（tiktoken）。``None`` 时读
                ``EMBEDDING_TOKEN_ESTIMATOR`` 再取默认值。
                详见 ``src/chunk_tokenizer.py``。
        """
        self.parser = MarkdownASTParser()
        self.token_estimator = configure_chunk_tokenizer(token_estimator)
    
    def process(
        self,
        file_content: bytes,
        file_name: str,
        file_type: SupportedFileType | None = None,
        max_tokens: int = 512,
    ) -> ProcessResult:
        """处理文档
        
        Args:
            file_content: 文件内容（字节）
            file_name: 文件名
            file_type: 文件类型（可选，自动推断）
            max_tokens: 最大token数限制
        
        Returns:
            ProcessResult 包含文件ID、Markdown内容、节点列表和NodeChunk列表
        """
        file_id = str(uuid4())
        
        transformer = FileTransformer(
            file=file_content,
            file_name=file_name,
            file_id=file_id,
            as_type=file_type,
        )
        
        markdown_content = transformer.to_markdown()
        
        root_node, all_nodes = self.parser.parse_to_tree(
            markdown_content=markdown_content,
            file_id=file_id,
        )
        
        aggregate_tree(root_node, max_tokens=max_tokens)
        convert_tree(root_node, max_tokens=max_tokens)
        leaf_nodes = root_node.flatten()
        compute_overlaps(leaf_nodes)
        
        node_chunks = []
        for i, node in enumerate(leaf_nodes):
            chunk = NodeChunk.from_node(
                node=node,
                file_id=file_id,
                block_index=i,
                total_blocks=len(leaf_nodes),
            )
            node_chunks.append(chunk)
        
        return ProcessResult(
            file_id=file_id,
            file_name=file_name,
            file_type=transformer.file_meta.as_type,
            markdown_content=markdown_content,
            nodes=leaf_nodes,
            node_chunks=node_chunks,
        )
    
    def store(
        self,
        result: ProcessResult,
        doc_store: Any,
        vector_store: Any,
        embedder: Any,
        progress_callback: Callable[[str, int, int], None] | None = None,
    ) -> list[str]:
        """存储文档
        
        Args:
            result: 处理结果
            doc_store: MarkdownDocumentStore 实例
            vector_store: VectorStoreV2 实例
            embedder: Embedder 实例
            progress_callback: 进度回调函数 (stage, current, total)
        
        Returns:
            存储的 node_id 列表
        """
        doc_store.store_document(
            file_id=result.file_id,
            content=result.markdown_content,
            metadata={
                "file_name": result.file_name,
                "file_type": result.file_type,
            },
        )
        
        total = len(result.nodes)
        vectors = []
        for i, vec in enumerate(embedder.embed_nodes(result.nodes)):
            vectors.append(vec)
            if progress_callback:
                progress_callback("embedding", i + 1, total)
        
        node_ids = vector_store.add(result.node_chunks, vectors)
        
        if progress_callback:
            progress_callback("storing", 1, 1)
        
        return node_ids
    
    def process_and_store(
        self,
        file_content: bytes,
        file_name: str,
        doc_store: Any,
        vector_store: Any,
        embedder: Any,
        file_type: SupportedFileType | None = None,
        max_tokens: int = 512,
    ) -> tuple[ProcessResult, list[str]]:
        """处理并存储文档（便捷方法）
        
        Args:
            file_content: 文件内容（字节）
            file_name: 文件名
            doc_store: MarkdownDocumentStore 实例
            vector_store: VectorStoreV2 实例
            embedder: Embedder 实例
            file_type: 文件类型（可选）
            max_tokens: 最大token数限制
        
        Returns:
            (ProcessResult, node_id列表)
        """
        result = self.process(file_content, file_name, file_type, max_tokens)
        node_ids = self.store(result, doc_store, vector_store, embedder)
        return result, node_ids
