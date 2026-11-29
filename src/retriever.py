"""上下文感知检索器

实现两阶段检索策略，提高检索精度。

两阶段检索流程：
1. 粗检索：基于向量相似度获取候选集
2. 精排：基于上下文相关性重新排序

增强功能：
- 上下文窗口扩展
- 同文档块关联
- 重要性分数加权
- 可选重排序（reranker 注入式，默认关闭）
"""

import logging
from dataclasses import dataclass, field
from typing import Any

from .reranker import NoOpReranker, Reranker, get_reranker
from .vector_store_v2 import VectorStoreV2, SearchResultV2
from .db.types import BlockType

logger = logging.getLogger(__name__)


@dataclass
class RetrievalConfig:
    """检索配置
    
    Attributes:
        initial_limit: 初始检索数量
        final_limit: 最终返回数量
        min_score: 最小相似度阈值
        expand_context: 是否扩展上下文（返回相邻块）
        context_window: 上下文窗口大小（前后各多少块）
        importance_weight: 重要性分数权重（0.0-1.0）
        sibling_scan_limit: 查找相邻块时单次拉取同文件节点的上限
        rerank_weight: 重排序分数权重（0.0-1.0），仅在注入了 reranker 时生效
        rerank_max_chars: 送入 reranker 的单条候选文本长度上限
    """
    initial_limit: int = 20
    final_limit: int = 10
    min_score: float = 0.5
    expand_context: bool = True
    context_window: int = 1
    importance_weight: float = 0.2
    sibling_scan_limit: int = 500
    rerank_weight: float = 0.5
    rerank_max_chars: int = 1200


@dataclass
class EnhancedSearchResult:
    """增强搜索结果
    
    Attributes:
        result: 原始搜索结果
        reranked_score: 重排序后的分数
        context_blocks: 上下文相关块
        relevance_reason: 相关性原因说明
    """
    result: SearchResultV2
    reranked_score: float = 0.0
    context_blocks: list[SearchResultV2] = field(default_factory=list)
    relevance_reason: str = ""

    @property
    def node_id(self) -> str:
        return self.result.node_id

    @property
    def text(self) -> str:
        return self.result.content

    @property
    def score(self) -> float:
        return self.reranked_score if self.reranked_score > 0 else self.result.score


class ContextRetriever:
    """上下文感知检索器
    
    实现两阶段检索策略：
    1. 粗检索：使用向量相似度获取候选集
    2. 精排：基于上下文相关性重新排序
    
    Attributes:
        vector_store: 向量存储实例
        config: 检索配置
        reranker: 重排序器（默认取进程级 ``get_reranker()``，即不重排）
    """
    
    def __init__(
        self, 
        vector_store: VectorStoreV2,
        config: RetrievalConfig | None = None,
        reranker: Reranker | None = None,
    ) -> None:
        """初始化检索器
        
        Args:
            vector_store: 向量存储实例
            config: 检索配置，默认使用 RetrievalConfig()
            reranker: 可选重排序器。传入后，若 ``retrieve`` 同时提供了
                ``query_text``，则按 ``config.rerank_weight`` 融合重排分数。
                默认取进程级 ``get_reranker()``（``NoOpReranker``，行为不变）。
        """
        self.vector_store = vector_store
        self.config = config or RetrievalConfig()
        self.reranker: Reranker = reranker if reranker is not None else get_reranker()
    
    def retrieve(
        self,
        query_vector: list[float],
        block_type: BlockType | None = None,
        file_id: str | None = None,
        query_text: str | None = None,
    ) -> list[EnhancedSearchResult]:
        """执行两阶段检索
        
        Args:
            query_vector: 查询向量
            block_type: 可选的块类型过滤
            file_id: 可选的文件ID过滤
            query_text: 查询原文。仅在注入 reranker 后需要；缺省时跳过重排，
                退化为纯向量打分（保证向后兼容）。
            
        Returns:
            增强搜索结果列表
        """
        initial_results = self._initial_retrieval(
            query_vector, 
            block_type=block_type,
            file_id=file_id,
        )
        
        reranked_results = self._rerank(initial_results, query_text=query_text)
        
        final_results = reranked_results[:self.config.final_limit]
        
        if self.config.expand_context:
            final_results = self._expand_context(final_results)
        
        return final_results
    
    def _initial_retrieval(
        self,
        query_vector: list[float],
        block_type: BlockType | None = None,
        file_id: str | None = None,
    ) -> list[SearchResultV2]:
        """第一阶段：粗检索
        
        Args:
            query_vector: 查询向量
            block_type: 块类型过滤
            file_id: 文件ID过滤
            
        Returns:
            候选搜索结果列表
        """
        results = self.vector_store.query(
            vector=query_vector,
            limit=self.config.initial_limit,
            block_type=block_type,
            file_id=file_id,
            min_importance=0.5 if self.config.importance_weight > 0 else None,
        )
        
        filtered = [
            r for r in results 
            if r.score >= self.config.min_score
        ]
        
        return filtered
    
    def _rerank(
        self,
        results: list[SearchResultV2],
        query_text: str | None = None,
    ) -> list[EnhancedSearchResult]:
        """第二阶段：精排
        
        基于以下因素重新排序：
        1. 原始相似度分数
        2. 重要性分数
        3. 块类型权重
        4. 标题路径相关性
        5. 可选：外部 reranker 给出的相关性分数
        
        Args:
            results: 候选结果列表
            query_text: 查询原文，用于调用 reranker
            
        Returns:
            重排序后的增强结果列表
        """
        rerank_scores = self._apply_reranker(query_text, results)
        enhanced_results = []
        
        for index, result in enumerate(results):
            type_weight = self._get_type_weight(result.block_type)
            importance_boost = result.importance_score * self.config.importance_weight
            
            semantic_score = result.score
            if rerank_scores is not None:
                weight = self.config.rerank_weight
                semantic_score = (1.0 - weight) * semantic_score + weight * rerank_scores[index]
            
            reranked_score = semantic_score * type_weight + importance_boost
            
            relevance_reason = self._build_relevance_reason(result)
            
            enhanced_results.append(EnhancedSearchResult(
                result=result,
                reranked_score=reranked_score,
                relevance_reason=relevance_reason,
            ))
        
        enhanced_results.sort(key=lambda x: x.reranked_score, reverse=True)
        
        return enhanced_results
    
    def _apply_reranker(
        self,
        query_text: str | None,
        results: list[SearchResultV2],
    ) -> list[float] | None:
        """调用 reranker 并归一化其分数。

        任何失败（未提供 query_text、无 reranker、异常、长度不符）都只记录
        日志并返回 ``None``，让检索退化为纯向量打分，**绝不中断检索链路**。

        Args:
            query_text: 查询原文
            results: 候选结果列表

        Returns:
            与 ``results`` 等长、落在 [0, 1] 的分数列表；不适用时返回 None
        """
        if isinstance(self.reranker, NoOpReranker) or not results:
            return None
        if not query_text:
            logger.warning(
                "已配置 reranker '%s' 但未提供 query_text，本次跳过重排",
                self.reranker.name,
            )
            return None

        documents = [self._rerank_document(r) for r in results]
        try:
            raw_scores = self.reranker.rerank(query_text, documents)
        except Exception as exc:  # noqa: BLE001 - 重排失败不应中断检索
            logger.warning("reranker '%s' 执行失败，回退到纯向量打分: %s",
                           self.reranker.name, exc)
            return None

        if len(raw_scores) != len(results):
            logger.warning(
                "reranker '%s' 返回 %d 个分数，与 %d 个候选不符，本次跳过重排",
                self.reranker.name, len(raw_scores), len(results),
            )
            return None

        return self._normalize(raw_scores)

    @staticmethod
    def _normalize(scores: list[float]) -> list[float]:
        """min-max 归一化到 [0, 1]；全等时统一返回 1.0（不改变相对顺序）。"""
        lo = min(scores)
        hi = max(scores)
        if hi - lo < 1e-12:
            return [1.0] * len(scores)
        span = hi - lo
        return [(s - lo) / span for s in scores]

    def _rerank_document(self, result: SearchResultV2) -> str:
        """构造送入 reranker 的候选文本。

        与建库时一致地带上标题路径，并截断到 ``rerank_max_chars``
        （cross-encoder 类模型输入长度有限，过长会被截断或拖慢推理）。

        Args:
            result: 搜索结果

        Returns:
            候选文本
        """
        parts = []
        if result.breadcrumb:
            parts.append(f"[文档位置: {result.breadcrumb}]")
        if result.content:
            parts.append(result.content)
        text = "\n".join(parts)
        limit = self.config.rerank_max_chars
        if limit > 0 and len(text) > limit:
            text = text[:limit]
        return text
    
    def _get_type_weight(self, block_type: BlockType) -> float:
        """获取块类型权重
        
        表格和图片通常包含更密集的信息，给予稍高权重。
        
        Args:
            block_type: 块类型
            
        Returns:
            类型权重
        """
        weights = {
            "table": 1.1,
            "image": 1.05,
            "mixed": 1.08,
            "text": 1.0,
        }
        return weights.get(block_type, 1.0)
    
    def _build_relevance_reason(self, result: SearchResultV2) -> str:
        """构建相关性原因说明
        
        Args:
            result: 搜索结果
            
        Returns:
            相关性原因说明文本
        """
        reasons = []
        
        if result.heading_path:
            heading_context = " > ".join(result.heading_path)
            reasons.append(f"位于: {heading_context}")
        
        if result.block_type != "text":
            type_names = {
                "table": "表格",
                "image": "图片",
                "mixed": "图文混合",
            }
            reasons.append(f"类型: {type_names.get(result.block_type, result.block_type)}")
        
        if result.importance_score > 1.0:
            reasons.append(f"重要性: {result.importance_score:.1f}")
        
        if result.images:
            reasons.append(f"包含 {len(result.images)} 张图片")
        
        return " | ".join(reasons) if reasons else "文本匹配"
    
    def _expand_context(
        self, 
        results: list[EnhancedSearchResult]
    ) -> list[EnhancedSearchResult]:
        """扩展上下文
        
        为每个结果添加相邻块的上下文信息。
        
        **性能**：原实现对每个结果都单独扫一次同文件节点（``final_limit=10`` 就是
        10 次全文件扫描），且每次扫描默认 ``include_content=True``，会为扫到的
        每个兄弟节点做一次 SQLite 读取 + zlib 解压 + 字符串切片——实测 1500 点 /
        单文件 500 节点时，开启上下文扩展让查询从 28ms 涨到 360ms（12.6x），
        每次查询产生约 5000 次内容切片，而这些内容此前**从未被使用**
        （CLI/MCP 只取 ``len(context_blocks)``）。
        
        现在改为：按 ``file_id`` 去重后**每个文件只扫一次**、且扫描时不取内容，
        最后只对真正选中的相邻块按需补齐内容（通常每结果 2 个，共 20 次切片）。
        
        Args:
            results: 重排序后的结果列表
            
        Returns:
            带上下文的增强结果列表
        """
        if not results:
            return results

        # 每个文件只扫一次，且不取内容
        index_by_file: dict[str, dict[int, SearchResultV2]] = {}
        for file_id in {enhanced.result.file_id for enhanced in results}:
            if not file_id:
                continue
            siblings = self.vector_store.query(
                file_id=file_id,
                limit=self.config.sibling_scan_limit,
                include_content=False,
            )
            index_by_file[file_id] = {item.block_index: item for item in siblings}

        for enhanced in results:
            context_blocks = self._pick_adjacent(
                enhanced.result, index_by_file.get(enhanced.result.file_id, {})
            )
            self._fill_content(context_blocks)
            enhanced.context_blocks = context_blocks
        
        return results
    
    def _pick_adjacent(
        self,
        result: SearchResultV2,
        by_index: dict[int, SearchResultV2],
    ) -> list[SearchResultV2]:
        """从同文件节点索引中挑出相邻块（按距离由近到远）。

        Args:
            result: 当前搜索结果
            by_index: 同文件节点的 ``block_index -> 结果`` 映射

        Returns:
            相邻块列表
        """
        adjacent: list[SearchResultV2] = []
        for offset in range(1, max(self.config.context_window, 0) + 1):
            for idx in (result.block_index - offset, result.block_index + offset):
                if idx < 0:
                    continue
                found = by_index.get(idx)
                if found is not None:
                    adjacent.append(found)
        return adjacent

    def _fill_content(self, results: list[SearchResultV2]) -> None:
        """为相邻块按需补齐内容（扫描阶段刻意没取，避免无谓的解压开销）。

        内容缺失时保持空串，不影响功能。

        Args:
            results: 需要补内容的相邻块
        """
        for item in results:
            if item.content or not item.file_id:
                continue
            if item.char_end <= item.char_start:
                continue
            try:
                item.content = self.vector_store.doc_store.get_content_slice(
                    item.file_id, item.char_start, item.char_end
                )
            except KeyError:
                pass

    def _get_adjacent_blocks(
        self, 
        result: SearchResultV2
    ) -> list[SearchResultV2]:
        """获取单个结果的相邻块（单文件扫描，保留以便单独调用）。

        批量路径请用 ``_expand_context``——它按文件去重，只扫一次。

        Args:
            result: 当前搜索结果

        Returns:
            相邻块列表（按距离由近到远）
        """
        siblings = self.vector_store.query(
            file_id=result.file_id,
            limit=self.config.sibling_scan_limit,
            include_content=False,
        )
        by_index = {item.block_index: item for item in siblings}
        adjacent = self._pick_adjacent(result, by_index)
        self._fill_content(adjacent)
        return adjacent
    
    def retrieve_by_heading(
        self,
        query_vector: list[float],
        heading_keywords: list[str],
        query_text: str | None = None,
    ) -> list[EnhancedSearchResult]:
        """按标题关键词检索
        
        优先检索标题路径中包含关键词的块。
        
        Args:
            query_vector: 查询向量
            heading_keywords: 标题关键词列表
            query_text: 查询原文（用于 reranker）
            
        Returns:
            增强搜索结果列表
        """
        all_results = self.retrieve(query_vector, query_text=query_text)
        
        def heading_score(result: EnhancedSearchResult) -> float:
            heading_text = " ".join(result.result.heading_path).lower()
            keyword_matches = sum(
                1 for kw in heading_keywords 
                if kw.lower() in heading_text
            )
            return keyword_matches
        
        all_results.sort(key=lambda x: (heading_score(x), x.reranked_score), reverse=True)
        
        return all_results[:self.config.final_limit]
    
    def retrieve_with_fallback(
        self,
        query_vector: list[float],
        fallback_threshold: float = 0.3,
        query_text: str | None = None,
    ) -> list[EnhancedSearchResult]:
        """带回退策略的检索
        
        如果高分结果不足，放宽条件重新检索。
        
        Args:
            query_vector: 查询向量
            fallback_threshold: 触发回退的分数阈值
            query_text: 查询原文（用于 reranker）
            
        Returns:
            增强搜索结果列表
        """
        results = self.retrieve(query_vector, query_text=query_text)
        
        if not results or results[0].score < fallback_threshold:
            original_min_score = self.config.min_score
            self.config.min_score = 0.0
            self.config.importance_weight = 0.0
            
            results = self.retrieve(query_vector, query_text=query_text)
            
            self.config.min_score = original_min_score
            self.config.importance_weight = 0.2
        
        return results
