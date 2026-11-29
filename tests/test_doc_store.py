"""测试 MarkdownDocumentStore 文档压缩存储功能"""

import pytest
import tempfile
import os

from src.db.doc_store import MarkdownDocumentStore


class TestMarkdownDocumentStore:
    """测试 MarkdownDocumentStore 类"""
    
    def test_store_and_get_document(self):
        """测试存储和获取文档"""
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = os.path.join(temp_dir, "test_docs.db")
            doc_store = MarkdownDocumentStore(db_path=db_path)
            
            file_id = "test-file-001"
            content = "# Test Document\n\nThis is a test content.\n\n## Section 1\n\nMore content here."
            metadata = {"file_name": "test.md", "file_type": "md"}
            
            doc_store.store_document(file_id, content, metadata)
            retrieved = doc_store.get_document(file_id)
            
            assert retrieved == content
            doc_store.close()
    
    def test_content_slice(self):
        """测试切片获取"""
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = os.path.join(temp_dir, "test_docs.db")
            doc_store = MarkdownDocumentStore(db_path=db_path)
            
            file_id = "test-file-002"
            content = "0123456789ABCDEFGHIJ"
            
            doc_store.store_document(file_id, content, {})
            slice_content = doc_store.get_content_slice(file_id, 5, 15)
            
            assert slice_content == "56789ABCDE"
            doc_store.close()
    
    def test_compression(self):
        """测试压缩效果"""
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = os.path.join(temp_dir, "test_docs.db")
            doc_store = MarkdownDocumentStore(db_path=db_path)
            
            file_id = "test-file-003"
            content = "A" * 10000
            
            doc_store.store_document(file_id, content, {})
            stats = doc_store.get_stats()
            
            assert stats["total_documents"] == 1
            assert stats["compression_ratio"] > 1.0
            doc_store.close()
    
    def test_cache_hit(self):
        """测试缓存命中"""
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = os.path.join(temp_dir, "test_docs.db")
            doc_store = MarkdownDocumentStore(db_path=db_path)
            
            file_id = "test-file-004"
            content = "Cached content"
            
            doc_store.store_document(file_id, content, {})
            doc_store.get_document(file_id)
            assert len(doc_store._cache) == 1
            
            doc_store.get_document(file_id)
            assert len(doc_store._cache) == 1
            doc_store.close()
    
    def test_cache_eviction(self):
        """测试缓存淘汰"""
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = os.path.join(temp_dir, "test_docs.db")
            doc_store = MarkdownDocumentStore(db_path=db_path, cache_size=10)
            
            for i in range(15):
                file_id = f"test-file-{i:03d}"
                content = f"Content {i}"
                doc_store.store_document(file_id, content, {})
            
            assert len(doc_store._cache) <= doc_store.cache_size
            doc_store.close()
    
    def test_delete_document(self):
        """测试删除文档"""
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = os.path.join(temp_dir, "test_docs.db")
            doc_store = MarkdownDocumentStore(db_path=db_path)
            
            file_id = "test-file-005"
            content = "To be deleted"
            
            doc_store.store_document(file_id, content, {})
            assert doc_store.exists(file_id)
            
            result = doc_store.delete_document(file_id)
            assert result is True
            assert not doc_store.exists(file_id)
            
            with pytest.raises(KeyError):
                doc_store.get_document(file_id)
            doc_store.close()
    
    def test_get_metadata(self):
        """测试获取元数据"""
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = os.path.join(temp_dir, "test_docs.db")
            doc_store = MarkdownDocumentStore(db_path=db_path)
            
            file_id = "test-file-006"
            content = "Content for metadata test"
            metadata = {"file_name": "meta.md", "file_type": "md", "custom": "value"}
            
            doc_store.store_document(file_id, content, metadata)
            meta = doc_store.get_metadata(file_id)
            
            assert meta.file_id == file_id
            assert meta.file_name == "meta.md"
            assert meta.file_type == "md"
            assert meta.content_length == len(content)
            doc_store.close()
    
    def test_list_documents(self):
        """测试列出文档"""
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = os.path.join(temp_dir, "test_docs.db")
            doc_store = MarkdownDocumentStore(db_path=db_path)
            
            for i in range(5):
                file_id = f"list-test-{i:03d}"
                content = f"Content {i}"
                metadata = {"file_name": f"doc{i}.md", "file_type": "md"}
                doc_store.store_document(file_id, content, metadata)
            
            docs = doc_store.list_documents(limit=10)
            assert len(docs) == 5
            
            docs_md = doc_store.list_documents(file_type="md", limit=10)
            assert len(docs_md) == 5
            doc_store.close()
    
    def test_update_metadata(self):
        """测试更新元数据"""
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = os.path.join(temp_dir, "test_docs.db")
            doc_store = MarkdownDocumentStore(db_path=db_path)
            
            file_id = "test-file-007"
            content = "Content for update"
            metadata = {"file_name": "old.md", "file_type": "md"}
            
            doc_store.store_document(file_id, content, metadata)
            
            new_metadata = {"file_name": "new.md", "file_type": "md", "updated": True}
            result = doc_store.update_metadata(file_id, new_metadata)
            assert result is True
            
            meta = doc_store.get_metadata(file_id)
            assert meta.file_name == "new.md"
            doc_store.close()
    
    def test_count(self):
        """测试计数"""
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = os.path.join(temp_dir, "test_docs.db")
            doc_store = MarkdownDocumentStore(db_path=db_path)
            
            assert doc_store.count() == 0
            
            for i in range(3):
                file_id = f"count-test-{i:03d}"
                doc_store.store_document(file_id, f"Content {i}", {})
            
            assert doc_store.count() == 3
            doc_store.close()
    
    def test_clear_cache(self):
        """测试清空缓存"""
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = os.path.join(temp_dir, "test_docs.db")
            doc_store = MarkdownDocumentStore(db_path=db_path)
            
            file_id = "test-file-008"
            doc_store.store_document(file_id, "Content", {})
            assert len(doc_store._cache) == 1
            
            doc_store.clear_cache()
            assert len(doc_store._cache) == 0
            doc_store.close()

    def test_clear_removes_all_documents(self):
        """clear() 删除全部文档并返回删除数量（供 CLI drop --purge-docs 使用）。"""
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = os.path.join(temp_dir, "test_docs.db")
            doc_store = MarkdownDocumentStore(db_path=db_path)

            for i in range(4):
                doc_store.store_document(f"clear-test-{i:03d}", f"Content {i}", {})

            assert doc_store.count() == 4
            assert len(doc_store._cache) > 0

            removed = doc_store.clear()

            assert removed == 4
            assert doc_store.count() == 0
            assert len(doc_store._cache) == 0, "缓存也应一并清空"

            # 清空后仍可继续写入
            doc_store.store_document("after-clear", "Content", {})
            assert doc_store.count() == 1
            doc_store.close()

    def test_clear_on_empty_store_returns_zero(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = os.path.join(temp_dir, "test_docs.db")
            doc_store = MarkdownDocumentStore(db_path=db_path)
            assert doc_store.clear() == 0
            doc_store.close()
