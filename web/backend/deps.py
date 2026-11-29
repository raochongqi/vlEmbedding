"""Dependency Injection Module

Provides FastAPI dependencies for the Web UI backend.
All dependencies share the same AppContext to avoid Qdrant concurrent access issues.

``AppContext`` 是**存储的唯一所有者**（见 README「架构」一节）：它由本服务独占持有，
MCP 与 CLI 都通过 HTTP 调这里的路由，因此不会再出现本地 Qdrant 的独占锁冲突。
"""

from typing import Annotated

from fastapi import Depends

from src.app_context import AppContext, get_app_context
from src.db.doc_store import MarkdownDocumentStore
from src.document_processor import DocumentProcessor
from src.embedder import Embedder
from src.vector_store_v2 import VectorStoreV2


def get_ctx() -> AppContext:
    return get_app_context()


def get_embedder_from_ctx(ctx: AppContext = Depends(get_ctx)) -> Embedder:
    return ctx.get_embedder()


def get_doc_store_from_ctx(ctx: AppContext = Depends(get_ctx)) -> MarkdownDocumentStore:
    return ctx.get_doc_store()


def get_vector_store_from_ctx(
    ctx: AppContext = Depends(get_ctx),
    collection: str = "default",
) -> VectorStoreV2:
    return ctx.get_vector_store(collection)


def get_processor_from_ctx(ctx: AppContext = Depends(get_ctx)) -> DocumentProcessor:
    return ctx.get_processor()


AppContextDep = Annotated[AppContext, Depends(get_ctx)]
EmbedderDep = Annotated[Embedder, Depends(get_embedder_from_ctx)]
DocStoreDep = Annotated[MarkdownDocumentStore, Depends(get_doc_store_from_ctx)]
ProcessorDep = Annotated[DocumentProcessor, Depends(get_processor_from_ctx)]
