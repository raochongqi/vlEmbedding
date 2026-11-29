"""User API Router

用户侧API路由，提供查询和浏览功能。

相比原版新增 ``enhanced`` 检索增强（与 MCP 的 query 工具一致）。
"""

import base64
import io
import re

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response
from PIL import Image

from ..config import settings
from ..deps import AppContextDep
from ..schemas.query import (
    CollectionInfo,
    NodeDetail,
    QueryRequest,
    QueryResponse,
    QueryResult,
)

router = APIRouter(prefix="/user", tags=["user"])

_IMAGE_RE = re.compile(
    r"!\[([^\]]*)\]\(data:image/([^;]+);base64,([A-Za-z0-9+/=]+)\)"
)


def _image_uri(collection: str, node_id: str, index: int) -> str:
    return f"{settings.api_prefix}/user/nodes/{node_id}/images/{index}?collection={collection}"


@router.post("/query", response_model=QueryResponse)
async def query(
    request: QueryRequest,
    ctx: AppContextDep,
) -> QueryResponse:
    """向量相似度查询或元数据检索

    支持三种模式：
    - 文本查询：提供 text
    - 图文混合查询：提供 text 和 image_base64
    - 元数据检索：都不提供，仅使用过滤条件（必须提供至少一个过滤条件）

    设置 ``enhanced=true`` 会走检索增强（粗检索 → 类型权重重排 → 相邻块上下文），
    此时结果里额外返回 ``raw_score`` / ``relevance_reason`` / ``context_count``。
    """
    query_vector: list[float] | None = None

    if not ctx.has_collection(request.collection):
        # 不自动建集合：集合名拼错时应该明确报错，而不是"顺手创建一个空集合
        # 然后返回 0 条结果"——后者会被误读成"库里没有相关内容"。
        raise HTTPException(
            status_code=404,
            detail=f"未找到集合: {request.collection}（入库请用 POST {settings.api_prefix}/admin/files）",
        )

    if request.text or request.image_base64:
        images: list[Image.Image] = []
        if request.image_base64:
            try:
                image_bytes = base64.b64decode(request.image_base64)
                images.append(Image.open(io.BytesIO(image_bytes)))
            except Exception as e:
                raise HTTPException(status_code=400, detail=f"图片解析失败: {e}")

        query_vector = ctx.get_embedder().from_dict(request.text or "", images)

    vector_store = ctx.get_vector_store(request.collection)

    if request.enhanced:
        if query_vector is None:
            raise HTTPException(
                status_code=400, detail="检索增强需要提供 text 或 image_base64"
            )
        from src.retriever import ContextRetriever, RetrievalConfig

        config = RetrievalConfig(final_limit=request.limit, min_score=request.min_score)
        try:
            hits = ContextRetriever(vector_store, config).retrieve(
                query_vector,
                block_type=request.block_type,
                file_id=request.file_id,
                query_text=request.text or None,
            )
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

        results = [
            QueryResult(
                score=round(hit.score, 4),
                raw_score=round(hit.result.score, 4),
                content=hit.result.content or "",
                node_id=hit.result.node_id,
                file_id=hit.result.file_id,
                file_name=_file_name(ctx, hit.result.file_id),
                node_type=hit.result.node_type,
                block_type=hit.result.block_type,
                breadcrumb=hit.result.breadcrumb,
                block_index=hit.result.block_index,
                total_blocks=hit.result.total_blocks,
                importance_score=hit.result.importance_score,
                image_count=len(hit.result.images),
                generate_time=hit.result.generate_time,
                relevance_reason=hit.relevance_reason,
                context_count=len(hit.context_blocks),
                image_uris=[
                    _image_uri(request.collection, hit.result.node_id, i)
                    for i in range(len(hit.result.images))
                ],
            )
            for hit in hits
        ]
        return QueryResponse(
            success=True, total=len(results), enhanced=True, results=results
        )

    try:
        query_results_raw = vector_store.query(
            vector=query_vector,
            limit=request.limit,
            file_id=request.file_id,
            node_type=request.node_type,
            block_type=request.block_type,
            min_importance=request.min_importance,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    query_results = []
    for r in query_results_raw:
        query_results.append(QueryResult(
            score=round(r.score, 4),
            content=r.content,
            node_id=r.node_id,
            file_id=r.file_id,
            file_name=_file_name(ctx, r.file_id),
            node_type=r.node_type,
            block_type=r.block_type,
            breadcrumb=r.breadcrumb,
            block_index=r.block_index,
            total_blocks=r.total_blocks,
            importance_score=r.importance_score,
            image_count=len(r.images),
            generate_time=r.generate_time,
            image_uris=[
                _image_uri(request.collection, r.node_id, i)
                for i in range(len(r.images))
            ],
        ))

    return QueryResponse(
        success=True,
        total=len(query_results),
        enhanced=False,
        results=query_results,
    )


def _file_name(ctx: AppContextDep, file_id: str) -> str:
    """取文件名；文档已删除时返回空串（不抛错）。"""
    if not file_id:
        return ""
    try:
        return ctx.get_doc_store().get_metadata(file_id).file_name
    except KeyError:
        return ""


@router.get("/nodes/{node_id}", response_model=NodeDetail)
async def get_node(
    node_id: str,
    ctx: AppContextDep,
    collection: str = "default",
) -> NodeDetail:
    """获取节点详情"""
    if not ctx.has_collection(collection):
        raise HTTPException(status_code=404, detail=f"未找到集合: {collection}")

    result = ctx.get_vector_store(collection).get_by_node_id(node_id)

    if result is None:
        raise HTTPException(status_code=404, detail=f"未找到节点: {node_id}")

    return NodeDetail(
        node_id=result.node_id,
        content=result.content,
        images=result.images,
        file_id=result.file_id,
        file_name=_file_name(ctx, result.file_id),
        node_type=result.node_type,
        block_type=result.block_type,
        breadcrumb=result.breadcrumb,
        block_index=result.block_index,
        total_blocks=result.total_blocks,
        importance_score=result.importance_score,
        generate_time=result.generate_time,
    )


@router.get("/nodes/{node_id}/images/{image_index}")
async def get_node_image(
    node_id: str,
    image_index: int,
    ctx: AppContextDep,
    collection: str = "default",
) -> Response:
    """获取节点中的图片（二进制流，media_type 取自内嵌 data URI）"""
    if not ctx.has_collection(collection):
        raise HTTPException(status_code=404, detail=f"未找到集合: {collection}")

    result = ctx.get_vector_store(collection).get_by_node_id(node_id)

    if result is None:
        raise HTTPException(status_code=404, detail=f"未找到节点: {node_id}")

    matches = list(_IMAGE_RE.finditer(result.content or ""))
    if not matches:
        raise HTTPException(status_code=404, detail="该节点没有图片")

    if image_index < 0 or image_index >= len(matches):
        raise HTTPException(
            status_code=400,
            detail=f"图片索引超出范围: 索引 {image_index}，共 {len(matches)} 张图片",
        )

    image_bytes = base64.b64decode(matches[image_index].group(3))
    return Response(
        content=image_bytes, media_type=f"image/{matches[image_index].group(2)}"
    )


@router.get("/collections/{name}", response_model=CollectionInfo)
async def get_collection_info(
    name: str,
    ctx: AppContextDep,
) -> CollectionInfo:
    """获取集合信息"""
    if not ctx.has_collection(name):
        raise HTTPException(status_code=404, detail=f"未找到集合: {name}")

    vector_store = ctx.get_vector_store(name)

    return CollectionInfo(
        collection=name,
        node_count=vector_store.count(),
        document_count=ctx.get_doc_store().count(),
        vector_size=vector_store.vector_size,
        qdrant_url=ctx.qdrant_url or ctx.qdrant_path or "(memory)",
    )
