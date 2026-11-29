"""向量存储模块 V2

提供基于 Qdrant 的向量存储功能，配合 MarkdownDocumentStore 实现索引切片存储。

核心改动：
- payload 包含节点完整信息（包括 char_start/char_end）
- 查询时通过 doc_store 切片获取实际内容
"""

import gc
import logging
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Sequence, Optional
from uuid import UUID

from qdrant_client import QdrantClient
from qdrant_client.models import (
    Distance,
    VectorParams,
    PointStruct,
    Filter,
    FieldCondition,
    MatchValue,
    HasIdCondition,
    ValuesCount,
    Range,
    Condition,
    PayloadSchemaType,
)

from .db.doc_store import MarkdownDocumentStore
from .db.types import NodeChunk, BlockType

logger = logging.getLogger(__name__)


#: 需要建立 payload 索引的字段（与 query/remove/count 中的过滤条件一一对应）。
#: 不建索引时 Qdrant 会对全集合做线性扫描，数据量上来后过滤查询会明显变慢。
PAYLOAD_INDEX_FIELDS: dict[str, PayloadSchemaType] = {
    "file_id": PayloadSchemaType.KEYWORD,
    "node_type": PayloadSchemaType.KEYWORD,
    "block_type": PayloadSchemaType.KEYWORD,
    "importance_score": PayloadSchemaType.FLOAT,
}


@dataclass
class SearchResultV2:
    """搜索结果数据类 V2
    
    Attributes:
        node_id: 节点 ID
        score: 相似度分数
        content: 从原文切片获取的内容
        file_id: 所属文件 ID
        char_start: 字符起始偏移
        char_end: 字符结束偏移
        node_type: 节点类型
        breadcrumb: 面包屑路径
        depth: 节点深度
        heading_path: 标题路径
        block_index: 块索引
        total_blocks: 总块数
        block_type: 块类型
        importance_score: 重要性分数
        images: 图片信息列表
        overlap_prefix: 前文重叠
        overlap_suffix: 后文重叠
        generate_time: 生成时间
    """
    node_id: str
    score: float
    content: str = ""
    file_id: str = ""
    char_start: int = 0
    char_end: int = 0
    node_type: str = "text"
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
    generate_time: str = ""
    
    @classmethod
    def from_payload(
        cls,
        node_id: str,
        score: float,
        payload: dict[str, Any],
        content: str = "",
    ) -> "SearchResultV2":
        """从 Qdrant payload 构造实例
        
        Args:
            node_id: 节点 ID
            score: 相似度分数
            payload: Qdrant 返回的 payload 字典
            content: 切片获取的内容
        
        Returns:
            SearchResultV2 实例
        """
        return cls(
            node_id=node_id,
            score=score,
            content=content,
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


class VectorStoreV2:
    """向量存储管理器 V2
    
    配合 MarkdownDocumentStore 实现索引切片存储。
    payload 包含节点完整信息，查询时通过 doc_store 切片获取内容。
    
    Attributes:
        collection_name: 集合名称
        vector_size: 向量维度
        client: Qdrant 客户端实例
        doc_store: 文档存储实例
    
    Examples:
        from src.vector_store_v2 import VectorStoreV2
        from src.db.doc_store import MarkdownDocumentStore
        
        doc_store = MarkdownDocumentStore("./data/docs.db")
        vector_store = VectorStoreV2(
            collection_name="my_docs",
            doc_store=doc_store,
            qdrant_path="./data/qdrant"
        )
        
        # 添加
        node_ids = vector_store.add(nodes, vectors)
        
        # 查询
        results = vector_store.query(query_vector, limit=5)
    """
    
    def __init__(
        self,
        collection_name: str,
        doc_store: MarkdownDocumentStore,
        vector_size: int = 2048,
        qdrant_path: str | None = None,
        qdrant_url: str | None = None,
        client: QdrantClient | None = None,
    ) -> None:
        """初始化向量存储管理器
        
        Args:
            collection_name: 集合名称
            doc_store: 文档存储实例
            vector_size: 向量维度，默认 2048
            qdrant_path: Qdrant 本地文件路径，None 且无 qdrant_url 时使用内存模式
            qdrant_url: Qdrant Server 地址，如 "http://localhost:6333"
            client: 复用已有的 QdrantClient。**本地模式下同一存储目录只允许一个
                QdrantClient 实例**，因此一个进程要访问多个集合时，必须由调用方
                创建单个 client 并在此传入，否则第二个集合会抛
                "Storage folder ... is already accessed by another instance"。
        """
        self.collection_name = collection_name
        self.vector_size = vector_size
        self.doc_store = doc_store
        self.qdrant_url = qdrant_url
        
        if client is not None:
            self.client = client
            self._owns_client = False
        elif qdrant_url:
            self.client = QdrantClient(url=qdrant_url)
            self._owns_client = True
        elif qdrant_path:
            self.client = QdrantClient(path=qdrant_path)
            self._owns_client = True
        else:
            self.client = QdrantClient(":memory:")
            self._owns_client = True

        try:
            self._ensure_collection()
        except Exception:
            # 构造失败时必须释放 client：本地模式下 QdrantClient 会持有存储目录的
            # 文件锁，泄漏的 client 会让同进程后续任何访问该目录的操作失败
            # （报 "already accessed by another instance"）。
            if self._owns_client:
                self.client.close()
            raise
    
    def _ensure_collection(self) -> None:
        """确保集合存在，不存在则创建。

        集合已存在时校验向量维度是否与当前嵌入后端一致——不同维度的向量无法比较，
        换嵌入模型后必须换集合或重建索引。
        """
        if self.client.collection_exists(self.collection_name):
            existing = self.client.get_collection(self.collection_name)
            vectors_config = existing.config.params.vectors
            existing_size = getattr(vectors_config, "size", None)
            if existing_size is not None and existing_size != self.vector_size:
                raise ValueError(
                    f"集合 '{self.collection_name}' 的向量维度是 {existing_size}，"
                    f"与当前嵌入后端要求的 {self.vector_size} 不一致。"
                    f"请换一个集合名，或删除旧集合后用同一后端重建索引。"
                )
        else:
            self.client.create_collection(
                collection_name=self.collection_name,
                vectors_config=VectorParams(
                    size=self.vector_size,
                    distance=Distance.COSINE,
                ),
            )

        self._ensure_payload_indexes()

    def _ensure_payload_indexes(self) -> None:
        """为过滤字段建立 payload 索引（幂等）。

        ``query``/``remove``/``count_by_file_id`` 会在 ``file_id``、``node_type``、
        ``block_type``、``importance_score`` 上过滤。Qdrant 对未建索引的字段只能做
        全集合线性扫描，集合变大后过滤查询会显著变慢。

        **仅 Server 模式生效**：本地模式（``path=`` 或 ``:memory:``）的 Qdrant 实现
        完全忽略 payload 索引（调用时只会打印 ``Payload indexes have no effect in
        the local Qdrant`` 警告），因此这里跳过，避免产生误导性告警。

        建索引失败不应阻断主流程（例如只读挂载的存储），因此只记录日志。
        """
        if not self.qdrant_url:
            return

        for field_name, schema in PAYLOAD_INDEX_FIELDS.items():
            try:
                self.client.create_payload_index(
                    collection_name=self.collection_name,
                    field_name=field_name,
                    field_schema=schema,
                )
            except Exception as exc:  # noqa: BLE001 - 索引属优化项，失败不阻断
                logger.debug(
                    "为集合 '%s' 的字段 '%s' 建索引失败（不影响功能）: %s",
                    self.collection_name, field_name, exc,
                )
    
    def add(
        self,
        nodes: list[NodeChunk],
        vectors: list[list[float]],
    ) -> list[str]:
        """添加节点到向量数据库
        
        Args:
            nodes: NodeChunk 列表
            vectors: 对应的嵌入向量列表，需与 nodes 长度一致
        
        Returns:
            成功添加的 node_id 列表
        
        Raises:
            ValueError: nodes 和 vectors 长度不一致
        """
        if len(nodes) != len(vectors):
            raise ValueError(
                f"nodes 和 vectors 长度不一致: {len(nodes)} != {len(vectors)}"
            )
        
        points = []
        node_ids = []
        
        for node, vector in zip(nodes, vectors):
            point = PointStruct(
                id=node.node_id,
                vector=vector,
                payload=node.to_payload(),
            )
            points.append(point)
            node_ids.append(node.node_id)
        
        self.client.upsert(collection_name=self.collection_name, points=points)
        
        return node_ids
    
    def query(
        self,
        vector: list[float] | None = None,
        limit: int = 10,
        file_id: str | None = None,
        node_type: str | None = None,
        block_type: BlockType | None = None,
        min_importance: float | None = None,
        include_content: bool = True,
    ) -> list[SearchResultV2]:
        """向量相似度查询或元数据检索
        
        Args:
            vector: 查询向量，为 None 时进行元数据检索（必须提供至少一个过滤条件）
            limit: 返回数量上限
            file_id: 过滤文件 ID
            node_type: 过滤节点类型 (text/table/image)
            block_type: 过滤块类型 (text/table/image/mixed)
            min_importance: 最小重要性分数
            include_content: 是否包含切片内容
        
        Returns:
            搜索结果列表。向量查询时按相似度降序排列，
            元数据检索时按 ID 排序（score 固定为 1.0）
        
        Raises:
            ValueError: 元数据检索时未提供任何过滤条件
        """
        must_conditions: list[Condition] = []
        
        if file_id is not None:
            must_conditions.append(
                FieldCondition(
                    key="file_id",
                    match=MatchValue(value=file_id),
                )
            )
        
        if node_type is not None:
            must_conditions.append(
                FieldCondition(
                    key="node_type",
                    match=MatchValue(value=node_type),
                )
            )
        
        if block_type is not None:
            must_conditions.append(
                FieldCondition(
                    key="block_type",
                    match=MatchValue(value=block_type),
                )
            )
        
        if min_importance is not None:
            must_conditions.append(
                FieldCondition(
                    key="importance_score",
                    range=Range(gte=min_importance),
                )
            )
        
        query_filter: Filter | None = None
        if must_conditions:
            query_filter = Filter(must=must_conditions)
        
        if vector is not None:
            results = self.client.query_points(
                collection_name=self.collection_name,
                query=vector,
                limit=limit,
                query_filter=query_filter,
                with_payload=True,
            )
            
            search_results = []
            for point in results.points:
                if point.payload is not None:
                    content = ""
                    if include_content:
                        file_id_val = point.payload.get("file_id", "")
                        char_start = point.payload.get("char_start", 0)
                        char_end = point.payload.get("char_end", 0)
                        if file_id_val and char_end > char_start:
                            try:
                                content = self.doc_store.get_content_slice(
                                    file_id_val, char_start, char_end
                                )
                            except KeyError:
                                pass
                    
                    search_results.append(
                        SearchResultV2.from_payload(
                            node_id=str(point.id),
                            score=point.score,
                            payload=point.payload,
                            content=content,
                        )
                    )
            
            return search_results
        else:
            if not must_conditions:
                raise ValueError(
                    "元数据检索必须提供至少一个过滤条件 "
                    "(file_id, node_type, block_type, min_importance)"
                )
            
            scroll_result = self.client.scroll(
                collection_name=self.collection_name,
                scroll_filter=query_filter,
                limit=limit,
                with_payload=True,
                with_vectors=False,
            )
            
            search_results = []
            for record in scroll_result[0]:
                if record.payload is not None:
                    content = ""
                    if include_content:
                        file_id_val = record.payload.get("file_id", "")
                        char_start = record.payload.get("char_start", 0)
                        char_end = record.payload.get("char_end", 0)
                        if file_id_val and char_end > char_start:
                            try:
                                content = self.doc_store.get_content_slice(
                                    file_id_val, char_start, char_end
                                )
                            except KeyError:
                                pass
                    
                    search_results.append(
                        SearchResultV2.from_payload(
                            node_id=str(record.id),
                            score=1.0,
                            payload=record.payload,
                            content=content,
                        )
                    )
            
            return search_results
    
    def get_by_node_id(
        self,
        node_id: str,
        include_content: bool = True,
    ) -> SearchResultV2 | None:
        """根据 node_id 获取节点
        
        Args:
            node_id: 节点 ID
            include_content: 是否包含切片内容
        
        Returns:
            SearchResultV2 实例，不存在则返回 None
        """
        results = self.client.retrieve(
            collection_name=self.collection_name,
            ids=[node_id],
            with_payload=True,
        )
        
        if not results:
            return None
        
        point = results[0]
        if point.payload is None:
            return None
        
        content = ""
        if include_content:
            file_id = point.payload.get("file_id", "")
            char_start = point.payload.get("char_start", 0)
            char_end = point.payload.get("char_end", 0)
            if file_id and char_end > char_start:
                try:
                    content = self.doc_store.get_content_slice(
                        file_id, char_start, char_end
                    )
                except KeyError:
                    pass
        
        return SearchResultV2.from_payload(
            node_id=str(point.id),
            score=1.0,
            payload=point.payload,
            content=content,
        )
    
    def remove(
        self,
        node_ids: list[str] | None = None,
        file_id: str | None = None,
    ) -> int:
        """删除节点
        
        Args:
            node_ids: 按 node_id 列表删除
            file_id: 按文件 ID 删除该文件的所有节点
        
        Returns:
            删除的数量
        
        Raises:
            ValueError: node_ids 和 file_id 同时指定或都未指定
        """
        if node_ids is not None and file_id is not None:
            raise ValueError("node_ids 和 file_id 不能同时指定")
        
        if node_ids is None and file_id is None:
            raise ValueError("必须指定 node_ids 或 file_id 其中之一")
        
        if node_ids is not None:
            has_id_list: list[int | str | UUID] = list(node_ids)
            self.client.delete(
                collection_name=self.collection_name,
                points_selector=Filter(
                    must=[
                        HasIdCondition(has_id=has_id_list),
                    ]
                ),
            )
            return len(node_ids)
        
        result = self.client.scroll(
            collection_name=self.collection_name,
            scroll_filter=Filter(
                must=[
                    FieldCondition(
                        key="file_id",
                        match=MatchValue(value=file_id),
                    )
                ]
            ),
            with_payload=False,
            with_vectors=False,
            limit=10000,
        )
        
        count = len(result[0])
        
        if count > 0:
            ids_to_delete: list[int | str | UUID] = [point.id for point in result[0]]
            self.client.delete(
                collection_name=self.collection_name,
                points_selector=Filter(
                    must=[
                        HasIdCondition(has_id=ids_to_delete),
                    ]
                ),
            )
        
        return count
    
    def count(self) -> int:
        """获取集合中的节点数量
        
        Returns:
            节点数量
        """
        info = self.client.get_collection(self.collection_name)
        return info.points_count or 0

    def count_by_file_id(self, file_id: str) -> int:
        """获取指定文件的节点数量
        
        Args:
            file_id: 文件 ID
            
        Returns:
            该文件的节点数量
        """
        result = self.client.count(
            collection_name=self.collection_name,
            count_filter=Filter(
                must=[
                    FieldCondition(
                        key="file_id",
                        match=MatchValue(value=file_id),
                    )
                ]
            ),
        )
        return result.count
    
    def list_file_ids(self) -> list[str]:
        """列出集合中出现过的所有 file_id（去重、已排序）。

        用于**集合级删除时精确清理文档库原文**：doc_store 不按集合分区，
        直接 ``doc_store.clear()`` 会连带删掉其他集合的原文，所以必须先问出
        「这个集合里到底有哪些文件」。

        Returns:
            该集合内出现过的 file_id 列表
        """
        return list_collection_file_ids(self.client, self.collection_name)

    def clear(self) -> None:
        """清空集合中的所有数据"""
        result = self.client.scroll(
            collection_name=self.collection_name,
            limit=10000,
            with_payload=False,
            with_vectors=False,
        )
        
        if result[0]:
            ids_to_delete: list[int | str | UUID] = [point.id for point in result[0]]
            self.client.delete(
                collection_name=self.collection_name,
                points_selector=ids_to_delete,
            )
    
    def close(self) -> None:
        """关闭客户端连接，释放资源

        复用外部传入的 client 时不关闭它（由创建方负责），否则同一进程里
        其他集合的 VectorStoreV2 会被连带失效。
        """
        if self._owns_client:
            self.client.close()


def list_collection_file_ids(
    client: QdrantClient,
    collection_name: str,
    page: int = 1000,
) -> list[str]:
    """列出集合内出现过的所有 ``file_id``（去重、已排序）。

    刻意做成「只吃 client」的自由函数而不只是 :class:`VectorStoreV2` 的方法：
    ``VectorStoreV2`` 构造时会校验向量维度，而**删除集合**恰恰需要在维度已经
    对不上的情况下也能问出「这个集合里有哪些文件」（例如换过
    ``EMBEDDING_TRUNCATE_DIM`` 之后）。这里只做 payload 扫描，不关心维度。

    分批 scroll 直到取尽——单次 ``limit`` 只是上限，不能假定一次能取完。

    Args:
        client: Qdrant 客户端
        collection_name: 集合名称
        page: 每批数量

    Returns:
        该集合内出现过的 file_id 列表
    """
    file_ids: set[str] = set()
    offset: Any = None

    while True:
        points, offset = client.scroll(
            collection_name=collection_name,
            with_payload=["file_id"],
            with_vectors=False,
            limit=page,
            offset=offset,
        )
        for point in points:
            value = (point.payload or {}).get("file_id")
            if value:
                file_ids.add(str(value))
        if offset is None:
            break

    return sorted(file_ids)


def _remove_collection_dir(qdrant_path: str, collection_name: str) -> bool:
    """删除本地 Qdrant 布局下的某个集合目录。

    Qdrant 的 ``delete_collection`` 在本地模式下**删不掉已经打开过的
    ``storage.sqlite``**（执行删除的 client 自己持有该文件句柄，Windows 上尤其明显），
    残留文件会让之后新建的同名集合**悄悄读到旧数据**——集合配置是新的维度、
    数据却是旧的。因此必须补一次显式清理。

    调用前必须确保没有任何存活的 client 持有该集合，否则删除会失败。

    Args:
        qdrant_path: Qdrant 本地存储路径
        collection_name: 集合名称

    Returns:
        集合目录已不存在返回 True
    """
    target = Path(qdrant_path).resolve() / "collection" / collection_name
    # 安全校验：只删 Qdrant 本地布局下的集合目录
    if not (
        target.is_dir()
        and target.parent.name == "collection"
        and (target / "storage.sqlite").exists()
    ):
        return not target.exists()

    shutil.rmtree(target, ignore_errors=True)
    if target.exists():
        logger.warning(
            "集合 %s 的磁盘目录未能完全删除（%s），可能仍被其他进程或存活 client 占用，"
            "请在无其他实例访问时手动清理",
            collection_name,
            target,
        )
        return False
    return True


def drop_collection(
    collection_name: str,
    qdrant_path: str | None = None,
    qdrant_url: str | None = None,
    client: QdrantClient | None = None,
) -> bool:
    """彻底删除一个集合（含其维度配置与磁盘数据）。

    与 :meth:`VectorStoreV2.clear` 的区别：``clear`` 只删点、集合配置还在，
    因此**换嵌入维度后仍然打不开**；只有删除集合本身才能重建。
    本函数绕过维度校验（直接操作 Qdrant），是换 ``EMBEDDING_TRUNCATE_DIM``
    或换后端后重建索引的正规入口。

    注意：在长驻进程（REST / MCP）里**不要**直接用它——共享 client 仍持有
    该集合的 sqlite 句柄，会删不干净磁盘。那种情况请用
    :meth:`src.app_context.AppContext.drop_collection`，它会先释放共享 client。

    Args:
        collection_name: 集合名称
        qdrant_path: Qdrant 本地存储路径（本进程独占时使用）
        qdrant_url: Qdrant Server 地址
        client: 复用已有 client（调用方需自行保证已释放其文件句柄）

    Returns:
        集合原本存在并已删除返回 True；原本不存在返回 False
    """
    owns_client = client is None
    if client is None:
        if qdrant_url:
            client = QdrantClient(url=qdrant_url)
        elif qdrant_path:
            client = QdrantClient(path=qdrant_path)
        else:
            client = QdrantClient(":memory:")

    existed = client.collection_exists(collection_name)
    if existed:
        client.delete_collection(collection_name=collection_name)

    if owns_client:
        client.close()
        # close() 只释放锁文件，各集合的 sqlite 连接要等对象被回收才关闭
        del client
        gc.collect()

    if existed and qdrant_path:
        _remove_collection_dir(qdrant_path, collection_name)

    return existed
