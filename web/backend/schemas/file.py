"""File Schemas

文件上传和管理相关的请求和响应模型定义。

删除相关的模型只有两个，对应 ``routers/admin.py`` 里仅存的两条删除路由
（见 README「REST API」一节）：``DeleteResponse``（删文件）与 ``DeleteCollectionResponse``
（删集合）。原版的 ``DeleteNodesRequest`` / ``PurgeDocumentsResponse`` /
``UploadResponse`` 已随冗余路由一并移除。
"""

from pydantic import BaseModel, Field


class FileInfo(BaseModel):
    file_id: str = Field(description="文件ID")
    file_name: str | None = Field(default=None, description="文件名")
    file_type: str | None = Field(default=None, description="文件类型")
    node_count: int = Field(default=0, description="节点数量")
    content_length: int = Field(default=0, description="内容长度")
    create_time: str | None = Field(default=None, description="创建时间")


class FileDetail(BaseModel):
    file_id: str = Field(description="文件ID")
    file_name: str | None = Field(default=None, description="文件名")
    file_type: str | None = Field(default=None, description="文件类型")
    node_count: int = Field(default=0, description="节点数量")
    content_length: int = Field(default=0, description="内容长度")
    create_time: str | None = Field(default=None, description="创建时间")
    content: str = Field(default="", description="Markdown 内容")


class FileListResponse(BaseModel):
    success: bool = True
    files: list[FileInfo] = Field(description="文件列表")
    total: int = Field(description="文件总数")


class DeleteResponse(BaseModel):
    success: bool = True
    removed_count: int = Field(description="删除的节点数量")
    removed_document: bool = Field(
        default=False, description="是否同时删除了文档库中的原文"
    )
    message: str = Field(description="操作消息")


class CollectionListResponse(BaseModel):
    success: bool = True
    collections: list[str] = Field(description="集合名称列表")
    total: int = Field(description="集合总数")


class DeleteCollectionResponse(BaseModel):
    success: bool = True
    collection: str = Field(description="集合名称")
    dropped: bool = Field(description="集合本身是否已从磁盘删除")
    removed_nodes: int = Field(default=0, description="删除的节点数量")
    removed_documents: int = Field(default=0, description="同时删除的原文数量")
    message: str = Field(description="操作消息")
