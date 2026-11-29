"""Configuration Module

Centralized configuration management for the Web UI backend.

与原版的差异：

* ``vector_size`` 不再是可配置常量，而是**跟随后端配置**（``EMBEDDING_BACKEND``）——
  原版写死 2048（qwen/llama.cpp 时代），本仓库 gemma 默认 512。
* ``qdrant_url`` **默认为 None**，即默认走本地文件模式（``qdrant_path``），
  开箱即用。原版默认 ``http://localhost:6333``，没有 server 时直接连不上。
  注意：本地模式下 Qdrant 对存储目录是**独占锁**，所以 REST / CLI / MCP
  三者不能同时访问同一份存储；需要并发就起一个 Qdrant server 并设置
  ``EMBEDDING_QDRANT_URL=http://localhost:6333``。
* 去掉 ``llama_cpp_server_url``（本仓库已无 llama.cpp 后端）。
"""

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

from src.config import get_backend


class Settings(BaseSettings):
    """Application settings

    Attributes:
        qdrant_path: Path to Qdrant local storage（qdrant_url 为空时生效）
        qdrant_url: Qdrant Server URL；设置后走 server 模式，可并发访问
        doc_store_path: Path to document store SQLite database
        default_collection: Default collection name
        api_prefix: API route prefix
        api_host / api_port: uvicorn 监听地址（原版为 0.0.0.0:8001，
            与 ``web/frontend`` 的 vite 代理一致）
        api_url: MCP / CLI 连接本服务的地址（``EMBEDDING_API_URL``）。
            与 ``api_host/api_port`` 分开：``api_host`` 是**监听**地址（可以是
            0.0.0.0），``api_url`` 是**连接**地址（必须是可连的具体地址）。
            留空则按 ``api_port`` 推导为 ``http://127.0.0.1:{api_port}``。
        public_url: 对外（浏览器）可访问的地址（``EMBEDDING_PUBLIC_URL``）。
            用于拼图片的绝对 URL —— 容器化后它通常与 ``api_url`` 不同：
            ``api_url`` 是容器内怎么连，``public_url`` 是浏览器怎么连。
            留空则取 ``api_url``。
        cors_origins: Allowed CORS origins
        upload_dir: Directory for temporary file uploads
        max_upload_size: Maximum upload file size in bytes
        supported_file_types: 允许上传的扩展名
    """

    qdrant_path: str = "./data/qdrant"
    qdrant_url: str | None = None
    doc_store_path: str = "./data/doc_store.db"
    default_collection: str = "default"

    api_prefix: str = "/api"
    api_host: str = "0.0.0.0"
    api_port: int = 8001
    api_url: str = ""
    public_url: str = ""

    cors_origins: list[str] = ["http://localhost:5173", "http://localhost:3000"]

    upload_dir: str = "./uploads"
    max_upload_size: int = 100 * 1024 * 1024

    supported_file_types: list[str] = [
        "pdf", "md", "xlsx", "xls", "docx",
        "jpg", "jpeg", "png", "webp", "bmp",
    ]

    app_env: str = "development"
    debug: bool = False

    # 原版用的是已被 Pydantic 弃用的 class Config，这里改为 SettingsConfigDict
    model_config = SettingsConfigDict(env_file=".env", env_prefix="EMBEDDING_")

    @property
    def vector_size(self) -> int:
        """当前嵌入后端的向量维度。

        与 ``AppContext.get_vector_store`` 用的是同一个来源，避免两边不一致。
        """
        return get_backend().dim

    @property
    def backend_name(self) -> str:
        """当前嵌入后端名。"""
        return get_backend().name

    @property
    def client_api_url(self) -> str:
        """MCP / CLI 应使用的连接地址（``api_host`` 为 0.0.0.0 时不可连）。"""
        return self.api_url or f"http://127.0.0.1:{self.api_port}"

    @property
    def public_image_base_url(self) -> str:
        """拼图片绝对 URL 用的对外地址。"""
        return self.public_url or self.client_api_url

    def get_qdrant_path(self) -> Path:
        """Get absolute path to Qdrant local storage"""
        return Path(self.qdrant_path).resolve()

    def get_doc_store_path(self) -> Path:
        """Get absolute path to document store database"""
        return Path(self.doc_store_path).resolve()

    def get_upload_dir(self) -> Path:
        """Get absolute path to upload directory"""
        upload_path = Path(self.upload_dir).resolve()
        upload_path.mkdir(parents=True, exist_ok=True)
        return upload_path


settings = Settings()
