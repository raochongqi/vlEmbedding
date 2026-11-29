"""Admin API Router

管理侧API路由，提供文件上传、删除和集合管理功能。

删除接口只有两个（见 README「REST API」一节）——「文件」与「文档库原文」是**完整绑定**的，
不存在只删一半的中间态：

* ``DELETE /files/{file_id}``     删除该文件在向量库中的全部节点 **和**
  doc_store 里的原文。两者都不存在才算 404。
* ``DELETE /collections/{name}``  删除整个集合（含维度配置与磁盘数据）**和**
  该集合下所有文件的原文。原文是按 ``file_id`` 精确清理的，不是
  ``doc_store.clear()``——doc_store 不按集合分区，无差别清空会连带删掉
  其他集合的原文。

原版还有 ``DELETE /nodes``（按节点删）与一个 ``?drop=true`` 开关，现在都已移除：
节点级删除会留下「原文在、向量缺一块」的不一致状态；而 ``?drop`` 的存在理由
是换嵌入维度，当前维度已固定，不需要它。
"""

import json
from typing import Any

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import StreamingResponse

from src.vector_store_v2 import list_collection_file_ids

from ..config import settings
from ..deps import AppContextDep
from ..schemas.file import (
    CollectionListResponse,
    DeleteCollectionResponse,
    DeleteResponse,
    FileDetail,
    FileInfo,
    FileListResponse,
)

router = APIRouter(prefix="/admin", tags=["admin"])


def _validate_file_type(filename: str) -> None:
    ext = filename.split(".")[-1].lower()
    if ext not in settings.supported_file_types:
        raise HTTPException(
            status_code=400,
            detail=f"不支持的文件类型: {ext}，支持的类型: {', '.join(settings.supported_file_types)}",
        )


@router.post("/files")
async def upload_file(
    ctx: AppContextDep,
    file: UploadFile = File(...),
    collection: str = Form(default="default"),
) -> StreamingResponse:
    """上传文件并处理，以 SSE 流式返回处理进度"""
    if file.filename is None:
        raise HTTPException(status_code=400, detail="文件名不能为空")

    _validate_file_type(file.filename)

    file_content = await file.read()

    if len(file_content) > settings.max_upload_size:
        raise HTTPException(
            status_code=400,
            detail=f"文件大小超过限制: {len(file_content)} > {settings.max_upload_size}",
        )

    def sse_event(data: dict[str, Any]) -> str:
        return f"data: {json.dumps(data, ensure_ascii=False)}\n\n"

    def generate():
        try:
            yield sse_event({
                "stage": "processing", "progress": 0, "total": 1,
                "message": f"正在处理: {file.filename}",
            })

            result, node_ids = ctx.get_processor().process_and_store(
                file_content=file_content,
                file_name=file.filename,
                doc_store=ctx.get_doc_store(),
                vector_store=ctx.get_vector_store(collection),
                embedder=ctx.get_embedder(),
            )

            yield sse_event({
                "stage": "done",
                "progress": 1,
                "total": 1,
                "file_id": result.file_id,
                "file_name": result.file_name,
                "file_type": result.file_type,
                "node_count": len(node_ids),
                "message": f"已添加 {len(node_ids)} 个节点到集合 '{collection}'",
            })
        except Exception as e:  # noqa: BLE001 - SSE 里只能以事件形式报错
            yield sse_event({"stage": "error", "message": str(e)})

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/files", response_model=FileListResponse)
async def list_files(
    ctx: AppContextDep,
    collection: str = "default",
) -> FileListResponse:
    """获取文件列表。

    文件来自文档库（全局，不按集合分区），节点数按集合统计。
    **集合不存在时不创建它**——只是 node_count 一律为 0；否则一次
    ``GET /admin/files`` 就会在 ``meta.json`` 里留下一个幽灵空集合。
    """
    doc_store = ctx.get_doc_store()
    documents = doc_store.list_documents(limit=10000)
    collection_exists = ctx.has_collection(collection)
    vector_store = ctx.get_vector_store(collection) if collection_exists else None

    files = []
    for doc in documents:
        node_count = 0
        if vector_store is not None:
            try:
                node_count = vector_store.count_by_file_id(doc.file_id)
            except Exception:
                node_count = 0

        files.append(FileInfo(
            file_id=doc.file_id,
            file_name=doc.file_name,
            file_type=doc.file_type,
            node_count=node_count,
            content_length=doc.content_length,
            create_time=doc.create_time,
        ))

    return FileListResponse(success=True, files=files, total=len(files))


@router.get("/files/{file_id}", response_model=FileDetail)
async def get_file(
    file_id: str,
    ctx: AppContextDep,
    collection: str = "default",
) -> FileDetail:
    """获取文件详情（含 Markdown 内容预览）"""
    doc_store = ctx.get_doc_store()

    try:
        meta = doc_store.get_metadata(file_id)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"未找到文件: {file_id}")

    try:
        node_count = ctx.get_vector_store(collection).count_by_file_id(file_id)
    except (ValueError, AttributeError):
        node_count = 0

    try:
        content = doc_store.get_document(file_id)
    except KeyError:
        content = ""

    return FileDetail(
        file_id=meta.file_id,
        file_name=meta.file_name,
        file_type=meta.file_type,
        node_count=node_count,
        content_length=meta.content_length,
        create_time=meta.create_time,
        content=content,
    )


@router.delete("/files/{file_id}", response_model=DeleteResponse)
async def delete_file(
    file_id: str,
    ctx: AppContextDep,
    collection: str = "default",
) -> DeleteResponse:
    """按文件ID删除：向量节点与原文一起删，两者完整绑定。

    向量库和文档库都没有这个 ``file_id`` 时返回 404——一个什么都没删掉的
    删除请求应当可见地失败，而不是回一句 success。
    """
    try:
        removed_count = ctx.get_vector_store(collection).remove(file_id=file_id)
    except ValueError:
        # 集合不存在（或维度对不上）：向量这边没有可删的，继续尝试清原文
        removed_count = 0

    removed_document = ctx.get_doc_store().delete_document(file_id)

    if removed_count == 0 and not removed_document:
        raise HTTPException(status_code=404, detail=f"未找到文件: {file_id}")

    return DeleteResponse(
        success=True,
        removed_count=removed_count,
        removed_document=removed_document,
        message=(
            f"已删除 {removed_count} 个节点"
            + ("及文档原文" if removed_document else "（文档库中无该原文）")
        ),
    )


@router.get("/collections", response_model=CollectionListResponse)
async def list_collections(
    ctx: AppContextDep,
) -> CollectionListResponse:
    """获取集合列表"""
    collections = [
        c.name for c in ctx.get_client().get_collections().collections
    ]
    return CollectionListResponse(
        success=True, collections=collections, total=len(collections)
    )


@router.delete("/collections/{name}", response_model=DeleteCollectionResponse)
async def delete_collection(
    name: str,
    ctx: AppContextDep,
) -> DeleteCollectionResponse:
    """删除整个集合：向量、集合配置/磁盘数据、以及该集合全部文件的原文。

    原文是**按 file_id 精确清理**的（先 ``scroll`` 出该集合涉及的 file_id，
    再批量删），不是 ``doc_store.clear()``——doc_store 不按集合分区，
    无差别清空会连带删掉别的集合的原文。

    这里刻意用 ``list_collection_file_ids(client, ...)`` 而不是
    ``ctx.get_vector_store(name)``：后者会校验向量维度，而删除集合恰恰要能在
    维度已经对不上的情况下也能工作。
    """
    client = ctx.get_client()

    if not client.collection_exists(name):
        raise HTTPException(status_code=404, detail=f"未找到集合: {name}")

    file_ids = list_collection_file_ids(client, name)
    node_count = client.count(collection_name=name).count

    # drop_collection 会先释放共享 client 再清磁盘：
    # 否则本地模式下 storage.sqlite 删不干净，重建同名集合会静默读到旧数据。
    existed = ctx.drop_collection(name)
    removed_documents = ctx.get_doc_store().delete_documents(file_ids)

    return DeleteCollectionResponse(
        success=True,
        collection=name,
        dropped=existed,
        removed_nodes=node_count,
        removed_documents=removed_documents,
        message=(
            f"已删除集合 '{name}'（{node_count} 个节点、"
            f"{removed_documents} 篇原文）"
        ),
    )
