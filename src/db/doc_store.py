"""Markdown文档压缩存储模块

提供基于 SQLite 的文档压缩存储功能，支持 LRU 缓存和切片获取。
"""

import zlib
import json
import sqlite3
from dataclasses import dataclass, field
from typing import Any, Optional, Sequence
from datetime import datetime
from pathlib import Path
from threading import Lock


@dataclass
class DocumentRecord:
    """文档记录数据类
    
    Attributes:
        file_id: 文件唯一标识
        file_name: 文件名
        file_type: 文件类型 (pdf/md/xlsx/docx/image)
        compressed_content: 压缩后的内容 (bytes)
        create_time: 创建时间
        metadata: 元数据字典 (JSON)
    """
    file_id: str
    file_name: str
    file_type: str
    compressed_content: bytes
    create_time: str
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class DocumentMetadata:
    """文档元数据（不含内容）
    
    Attributes:
        file_id: 文件唯一标识
        file_name: 文件名
        file_type: 文件类型
        create_time: 创建时间
        metadata: 扩展元数据
        content_length: 原始内容长度（解压后）
    """
    file_id: str
    file_name: str
    file_type: str
    create_time: str
    metadata: dict[str, Any] = field(default_factory=dict)
    content_length: int = 0


class MarkdownDocumentStore:
    """Markdown文档压缩存储管理器
    
    使用 SQLite 存储压缩后的 Markdown 文档，支持 LRU 缓存热点文档。
    保持持久连接，支持多线程并发访问。
    
    Attributes:
        db_path: SQLite 数据库路径
        cache_size: LRU 缓存大小
    
    Examples:
        store = MarkdownDocumentStore("./data/docs.db")
        
        # 存储文档
        store.store_document(
            file_id="xxx",
            content="# Title\\n\\nContent...",
            metadata={"file_name": "doc.md", "file_type": "md"}
        )
        
        # 获取文档
        content = store.get_document("xxx")
        
        # 切片获取
        slice_content = store.get_content_slice("xxx", 0, 100)
    """
    
    def __init__(
        self,
        db_path: str = "./data/doc_store.db",
        cache_size: int = 100,
    ) -> None:
        """初始化文档存储管理器
        
        Args:
            db_path: SQLite 数据库路径
            cache_size: LRU 缓存大小，默认 100 个文档
        """
        self.db_path = db_path
        self.cache_size = cache_size
        self._cache: dict[str, str] = {}
        self._cache_order: list[str] = []
        self._lock = Lock()
        
        if db_path != ":memory:":
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        
        self._conn = sqlite3.connect(
            db_path,
            check_same_thread=False,
        )
        self._init_db()
    
    def _init_db(self) -> None:
        """初始化 SQLite 数据库表"""
        self._conn.execute("PRAGMA journal_mode=WAL;")
        self._conn.execute("""
            CREATE TABLE IF NOT EXISTS documents (
                file_id TEXT PRIMARY KEY,
                file_name TEXT,
                file_type TEXT,
                compressed_content BLOB,
                create_time TEXT,
                metadata TEXT,
                content_length INTEGER
            )
        """)
        self._conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_file_type ON documents(file_type)
        """)
        self._conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_create_time ON documents(create_time)
        """)
        self._conn.commit()
    
    def _compress(self, content: str) -> bytes:
        """压缩字符串内容"""
        return zlib.compress(content.encode("utf-8"), level=6)
    
    def _decompress(self, compressed: bytes) -> str:
        """解压内容"""
        return zlib.decompress(compressed).decode("utf-8")
    
    def _update_cache(self, file_id: str, content: str) -> None:
        """更新 LRU 缓存"""
        with self._lock:
            if file_id in self._cache:
                self._cache_order.remove(file_id)
                self._cache_order.append(file_id)
            else:
                if len(self._cache) >= self.cache_size:
                    oldest = self._cache_order.pop(0)
                    del self._cache[oldest]
                self._cache[file_id] = content
                self._cache_order.append(file_id)
    
    def _get_from_cache(self, file_id: str) -> Optional[str]:
        """从缓存获取文档"""
        with self._lock:
            if file_id in self._cache:
                self._cache_order.remove(file_id)
                self._cache_order.append(file_id)
                return self._cache[file_id]
            return None
    
    def store_document(
        self,
        file_id: str,
        content: str,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        """存储文档（压缩后存入 SQLite）
        
        Args:
            file_id: 文件唯一标识
            content: Markdown 内容
            metadata: 元数据，需包含 file_name 和 file_type
        """
        metadata = metadata or {}
        file_name = metadata.get("file_name", "")
        file_type = metadata.get("file_type", "md")
        create_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        
        compressed = self._compress(content)
        content_length = len(content)
        metadata_json = json.dumps(metadata, ensure_ascii=False)
        
        with self._lock:
            self._conn.execute("""
                INSERT OR REPLACE INTO documents
                (file_id, file_name, file_type, compressed_content, create_time, metadata, content_length)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (file_id, file_name, file_type, compressed, create_time, metadata_json, content_length))
            self._conn.commit()
        
        self._update_cache(file_id, content)
    
    def get_document(self, file_id: str) -> str:
        """获取文档（优先从缓存获取）
        
        Args:
            file_id: 文件 ID
        
        Returns:
            解压后的 Markdown 内容
        
        Raises:
            KeyError: 文档不存在
        """
        cached = self._get_from_cache(file_id)
        if cached is not None:
            return cached
        
        with self._lock:
            cursor = self._conn.execute(
                "SELECT compressed_content FROM documents WHERE file_id = ?",
                (file_id,)
            )
            row = cursor.fetchone()
            if row is None:
                raise KeyError(f"文档不存在: {file_id}")
            
            content = self._decompress(row[0])
        
        self._update_cache(file_id, content)
        return content
    
    def get_content_slice(
        self,
        file_id: str,
        start: int,
        end: int,
    ) -> str:
        """切片获取文档内容
        
        Args:
            file_id: 文件 ID
            start: 起始字符位置（包含）
            end: 结束字符位置（不包含）
        
        Returns:
            原文中 [start, end) 范围的子串
        """
        content = self.get_document(file_id)
        return content[start:end]
    
    def delete_document(self, file_id: str) -> bool:
        """删除文档
        
        Args:
            file_id: 文件 ID
        
        Returns:
            是否删除成功
        """
        with self._lock:
            if file_id in self._cache:
                del self._cache[file_id]
                self._cache_order.remove(file_id)
            
            cursor = self._conn.execute(
                "DELETE FROM documents WHERE file_id = ?",
                (file_id,)
            )
            self._conn.commit()
            return cursor.rowcount > 0
    
    def delete_documents(self, file_ids: Sequence[str]) -> int:
        """批量删除文档（单事务）。

        比循环调用 :meth:`delete_document` 少很多次加锁与提交，用于
        「删除整个集合时一并清掉它的全部原文」。

        Args:
            file_ids: 要删除的文件 ID 列表

        Returns:
            实际被删除的文档数（不存在的 id 不计入）
        """
        ids = list(dict.fromkeys(file_ids))  # 去重且保序
        if not ids:
            return 0

        with self._lock:
            for file_id in ids:
                if file_id in self._cache:
                    del self._cache[file_id]
                    self._cache_order.remove(file_id)

            placeholders = ",".join("?" * len(ids))
            cursor = self._conn.execute(
                f"DELETE FROM documents WHERE file_id IN ({placeholders})",
                ids,
            )
            self._conn.commit()
            return cursor.rowcount

    def exists(self, file_id: str) -> bool:
        """检查文档是否存在"""
        with self._lock:
            if file_id in self._cache:
                return True
            
            cursor = self._conn.execute(
                "SELECT 1 FROM documents WHERE file_id = ?",
                (file_id,)
            )
            return cursor.fetchone() is not None

    def clear(self) -> int:
        """删除全部文档。

        doc_store 不按集合分区，因此这是"清空所有原文"的语义。
        换嵌入维度重建索引、且不再需要旧原文时使用。

        注意：这里**不能**调用 ``self.count()``——``self._lock`` 是非重入的
        ``threading.Lock``，在持锁状态下再取一次会直接自死锁。

        Returns:
            被删除的文档数
        """
        with self._lock:
            cursor = self._conn.execute("SELECT COUNT(*) FROM documents")
            removed = cursor.fetchone()[0]

            self._cache.clear()
            self._cache_order.clear()
            self._conn.execute("DELETE FROM documents")
            self._conn.commit()
            return removed
    
    def get_metadata(self, file_id: str) -> DocumentMetadata:
        """获取文档元数据（不含内容）"""
        with self._lock:
            cursor = self._conn.execute(
                "SELECT file_id, file_name, file_type, create_time, metadata, content_length FROM documents WHERE file_id = ?",
                (file_id,)
            )
            row = cursor.fetchone()
            if row is None:
                raise KeyError(f"文档不存在: {file_id}")
            
            return DocumentMetadata(
                file_id=row[0],
                file_name=row[1],
                file_type=row[2],
                create_time=row[3],
                metadata=json.loads(row[4]) if row[4] else {},
                content_length=row[5] or 0,
            )
    
    def list_documents(
        self,
        file_type: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[DocumentMetadata]:
        """列出文档"""
        with self._lock:
            if file_type is not None:
                cursor = self._conn.execute("""
                    SELECT file_id, file_name, file_type, create_time, metadata, content_length
                    FROM documents
                    WHERE file_type = ?
                    ORDER BY create_time DESC
                    LIMIT ? OFFSET ?
                """, (file_type, limit, offset))
            else:
                cursor = self._conn.execute("""
                    SELECT file_id, file_name, file_type, create_time, metadata, content_length
                    FROM documents
                    ORDER BY create_time DESC
                    LIMIT ? OFFSET ?
                """, (limit, offset))
            
            results = []
            for row in cursor.fetchall():
                results.append(DocumentMetadata(
                    file_id=row[0],
                    file_name=row[1],
                    file_type=row[2],
                    create_time=row[3],
                    metadata=json.loads(row[4]) if row[4] else {},
                    content_length=row[5] or 0,
                ))
            return results
    
    def update_metadata(
        self,
        file_id: str,
        metadata: dict[str, Any],
    ) -> bool:
        """更新文档元数据"""
        metadata_json = json.dumps(metadata, ensure_ascii=False)
        file_name = metadata.get("file_name", "")
        file_type = metadata.get("file_type", "md")
        
        with self._lock:
            cursor = self._conn.execute("""
                UPDATE documents
                SET file_name = ?, file_type = ?, metadata = ?
                WHERE file_id = ?
            """, (file_name, file_type, metadata_json, file_id))
            self._conn.commit()
            return cursor.rowcount > 0
    
    def clear_cache(self) -> None:
        """清空缓存"""
        with self._lock:
            self._cache.clear()
            self._cache_order.clear()
    
    def count(self) -> int:
        """获取文档总数"""
        with self._lock:
            cursor = self._conn.execute("SELECT COUNT(*) FROM documents")
            return cursor.fetchone()[0]
    
    def get_stats(self) -> dict[str, Any]:
        """获取存储统计信息"""
        with self._lock:
            cursor = self._conn.execute("""
                SELECT
                    COUNT(*) as total,
                    SUM(content_length) as total_content_length,
                    SUM(LENGTH(compressed_content)) as total_compressed_size
                FROM documents
            """)
            row = cursor.fetchone()
            total = row[0] or 0
            total_content_length = row[1] or 0
            total_compressed_size = row[2] or 0
            
            compression_ratio = (
                total_content_length / total_compressed_size
                if total_compressed_size > 0 else 0
            )
            
            return {
                "total_documents": total,
                "total_content_length": total_content_length,
                "total_compressed_size": total_compressed_size,
                "compression_ratio": round(compression_ratio, 2),
                "cache_size": len(self._cache),
                "cache_capacity": self.cache_size,
            }
    
    def close(self) -> None:
        """关闭数据库连接"""
        with self._lock:
            self._conn.close()
