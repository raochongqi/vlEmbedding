"""Query Schemas

查询相关的请求和响应模型定义。

相比原版新增 ``enhanced`` / ``min_score``，与 MCP 的 ``query`` 工具保持一致，
使 REST 也能用上检索增强（类型权重重排 + 相邻块上下文）。
"""

from typing import Any, Literal

from pydantic import BaseModel, Field

BlockType = Literal["text", "table", "image", "mixed"]


class QueryRequest(BaseModel):
    text: str = Field(default="", description="查询文本")
    image_base64: str | None = Field(default=None, description="base64编码的图片数据")
    collection: str = Field(default="default", description="集合名称")
    limit: int = Field(default=10, ge=1, le=100, description="返回数量")
    file_id: str | None = Field(default=None, description="过滤文件ID")
    node_type: str | None = Field(default=None, description="过滤节点类型 (text/table/image)")
    block_type: BlockType | None = Field(
        default=None, description="过滤块类型 (text/table/image/mixed)"
    )
    min_importance: float | None = Field(
        default=None, ge=0.0, le=1.0, description="最小重要性分数"
    )
    enhanced: bool = Field(
        default=False, description="是否启用检索增强（重排 + 相邻块上下文）"
    )
    min_score: float = Field(
        default=0.5, description="检索增强的最小相似度阈值（enhanced=true 时生效）"
    )


class QueryResult(BaseModel):
    score: float = Field(description="相似度分数")
    content: str = Field(default="", description="文本内容")
    node_id: str = Field(description="节点ID")
    file_id: str = Field(description="所属文件ID")
    file_name: str = Field(default="", description="所属文件名")
    node_type: str = Field(default="text", description="节点类型")
    block_type: str = Field(default="text", description="块类型")
    breadcrumb: str = Field(default="", description="面包屑路径")
    block_index: int = Field(description="块索引")
    total_blocks: int = Field(description="总块数")
    importance_score: float = Field(default=1.0, description="重要性分数")
    image_count: int = Field(default=0, description="图片数量")
    generate_time: str = Field(default="", description="生成时间")
    # 仅 enhanced=true 时填充
    raw_score: float | None = Field(default=None, description="重排前的原始相似度")
    relevance_reason: str = Field(default="", description="相关性说明")
    context_count: int = Field(default=0, description="相邻块数量")
    image_uris: list[str] = Field(default_factory=list, description="图片资源 URI 列表")


class QueryResponse(BaseModel):
    success: bool = True
    total: int = Field(description="结果总数")
    enhanced: bool = Field(default=False, description="是否走了检索增强")
    results: list[QueryResult] = Field(description="查询结果列表")


class NodeDetail(BaseModel):
    node_id: str = Field(description="节点ID")
    content: str = Field(default="", description="文本内容")
    images: list[dict[str, Any]] = Field(default_factory=list, description="图片列表")
    file_id: str = Field(description="所属文件ID")
    file_name: str = Field(default="", description="所属文件名")
    node_type: str = Field(default="text", description="节点类型")
    block_type: str = Field(default="text", description="块类型")
    breadcrumb: str = Field(default="", description="面包屑路径")
    block_index: int = Field(description="块索引")
    total_blocks: int = Field(description="总块数")
    importance_score: float = Field(default=1.0, description="重要性分数")
    generate_time: str = Field(default="", description="生成时间")


class CollectionInfo(BaseModel):
    collection: str = Field(description="集合名称")
    node_count: int = Field(description="节点数量")
    document_count: int = Field(
        default=0, description="文档库中的原文总数（全局计数，doc_store 不按集合分区）"
    )
    vector_size: int = Field(default=0, description="向量维度（跟随后端配置）")
    qdrant_url: str = Field(description="Qdrant 路径或 Server 地址")
