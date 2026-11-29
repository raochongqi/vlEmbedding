"""应用共享上下文（存储的唯一所有者）。

本模块持有整个进程唯一的「Qdrant 客户端 / 文档库 / 嵌入器 / 文档处理器」实例，
也就是**唯一有权打开本地 Qdrant 存储**的地方。

架构约定（见 README「架构」一节）：

* ``web/backend``（REST 服务）是这套上下文的**唯一持有者与唯一写者**。
* ``src/mcp_server.py``（MCP 服务）与 ``cli.py`` 都是 REST 的 HTTP 客户端，
  自己**不再**构造 ``AppContext``，因此不会再出现
  ``Storage folder ./data/qdrant is already accessed by another instance``。

之所以放在 ``src/`` 而不是 ``web/backend/``：它是服务层对象，不依赖 FastAPI，
将来若有别的长驻入口（例如只读的批处理守护进程）也可以直接复用。
"""

from __future__ import annotations

import gc

from qdrant_client import QdrantClient

from .config import get_backend
from .db.doc_store import MarkdownDocumentStore
from .document_processor import DocumentProcessor
from .embedder import Embedder
from .vector_store_v2 import SearchResultV2, VectorStoreV2, _remove_collection_dir


class AppContext:
    """应用共享上下文

    单例管理器：整个进程共用一组「向量库 / 文档库 / 嵌入器」实例，
    避免每次请求都重新载入模型。

    支持 Qdrant Server 模式（``qdrant_url``）和本地文件模式（``qdrant_path``）。

    本地模式（``qdrant_path``）下 Qdrant 对同一存储目录只允许存在一个 client，
    因此这里**只创建一个 QdrantClient** 并共享给所有集合的 VectorStoreV2。
    """

    def __init__(
        self,
        qdrant_path: str = "./data/qdrant",
        qdrant_url: str | None = None,
        doc_store_path: str = "./data/doc_store.db",
    ) -> None:
        self.qdrant_path = qdrant_path
        self.qdrant_url = qdrant_url
        self.doc_store_path = doc_store_path

        self._processor: DocumentProcessor | None = None
        self._embedder: Embedder | None = None
        self._doc_store: MarkdownDocumentStore | None = None
        self._vector_stores: dict[str, VectorStoreV2] = {}
        self._client: QdrantClient | None = None

    def get_client(self) -> QdrantClient:
        """获取进程内共享的 QdrantClient（懒加载）。"""
        if self._client is None:
            if self.qdrant_url:
                self._client = QdrantClient(url=self.qdrant_url)
            elif self.qdrant_path:
                self._client = QdrantClient(path=self.qdrant_path)
            else:
                self._client = QdrantClient(":memory:")
        return self._client

    def get_processor(self) -> DocumentProcessor:
        if self._processor is None:
            self._processor = DocumentProcessor()
        return self._processor

    def get_embedder(self) -> Embedder:
        """按 EMBEDDING_BACKEND 配置构造嵌入器（懒加载）。"""
        if self._embedder is None:
            self._embedder = Embedder()
        return self._embedder

    def get_doc_store(self) -> MarkdownDocumentStore:
        if self._doc_store is None:
            self._doc_store = MarkdownDocumentStore(self.doc_store_path)
        return self._doc_store

    def get_vector_store(self, collection: str) -> VectorStoreV2:
        if collection not in self._vector_stores:
            self._vector_stores[collection] = VectorStoreV2(
                collection_name=collection,
                doc_store=self.get_doc_store(),
                vector_size=get_backend().dim,
                client=self.get_client(),
            )
        return self._vector_stores[collection]

    def has_collection(self, collection: str) -> bool:
        """集合是否已存在——**不会顺手创建它**。

        ``get_vector_store()`` 会通过 ``VectorStoreV2._ensure_collection`` 创建缺失的
        集合，这对写入路径是对的，但读路径上就成了"GET 有副作用"：集合名拼错一个字母，
        就会在 ``meta.json`` 里留下一个幽灵空集合，而调用方看到的是"没有结果"。
        读路径请先用本方法判断，再决定是 404 还是按 0 处理。
        """
        if collection in self._vector_stores:
            return True
        return bool(self.get_client().collection_exists(collection))

    def find_node(
        self, node_id: str, collection: str | None = None
    ) -> SearchResultV2 | None:
        """按节点 ID 查找结果（``collection`` 为空时依次在所有已打开集合中找）。

        Args:
            node_id: 节点 ID
            collection: 可选集合名，指定时只查该集合

        Returns:
            搜索结果，未找到返回 None
        """
        if collection is not None:
            return self.get_vector_store(collection).get_by_node_id(node_id)

        for name in list(self._vector_stores):
            found = self._vector_stores[name].get_by_node_id(node_id)
            if found is not None:
                return found
        return self.get_vector_store("default").get_by_node_id(node_id)

    def drop_collection(self, collection: str) -> bool:
        """彻底删除集合（含维度配置与磁盘数据），长驻进程内安全。

        注意：本地模式下 Qdrant 的 ``delete_collection`` 删不掉**已被本进程打开**的
        ``storage.sqlite``，所以必须先释放 client。代价是所有已经发出去的
        ``VectorStoreV2`` 引用会失效——它们会在下次 ``get_vector_store`` 时重建。

        Args:
            collection: 集合名称

        Returns:
            集合原本存在并已删除返回 True
        """
        client = self.get_client()
        existed = client.collection_exists(collection)

        if existed:
            client.delete_collection(collection_name=collection)

        # 必须先释放 client，否则 storage.sqlite 删不掉、重建后会读到旧数据
        self.close_client()

        if existed and self.qdrant_path:
            _remove_collection_dir(self.qdrant_path, collection)

        return existed

    def close_client(self) -> None:
        """释放共享 QdrantClient，并让所有集合缓存失效（单例本身仍可复用）。"""
        if self._client is not None:
            self._client.close()
            self._client = None
        self._vector_stores.clear()
        gc.collect()

    def close(self) -> None:
        """释放全部资源（嵌入器会话 / 文档库 / Qdrant 客户端）。"""
        if self._embedder is not None:
            self._embedder.close()
            self._embedder = None
        if self._doc_store is not None:
            self._doc_store.close()
            self._doc_store = None
        self.close_client()


_ctx: AppContext | None = None


def get_app_context() -> AppContext:
    """获取全局 AppContext 实例（不存在则按默认路径创建）。"""
    global _ctx
    if _ctx is None:
        _ctx = AppContext()
    return _ctx


def init_app_context(
    qdrant_path: str = "./data/qdrant",
    qdrant_url: str | None = None,
    doc_store_path: str = "./data/doc_store.db",
) -> AppContext:
    """初始化全局 AppContext（仅首次调用生效）。"""
    global _ctx
    if _ctx is None:
        _ctx = AppContext(
            qdrant_path=qdrant_path,
            qdrant_url=qdrant_url,
            doc_store_path=doc_store_path,
        )
    return _ctx


def reset_app_context() -> None:
    """丢弃全局 AppContext（先释放资源）。

    主要用于测试隔离与进程收尾：单例一旦被替换，旧的模型会话与 Qdrant
    文件句柄都必须显式关掉，否则本地模式下会留下锁文件。
    """
    global _ctx
    if _ctx is not None:
        _ctx.close()
    _ctx = None
