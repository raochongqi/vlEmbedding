"""测试 VectorStoreV2 向量存储功能"""

import pytest
import tempfile
import os
import gc
import numpy as np
from uuid import uuid4

from src.db.doc_store import MarkdownDocumentStore
from src.db.types import NodeChunk
from src.vector_store_v2 import VectorStoreV2


def make_uuid() -> str:
    """生成有效的 UUID 字符串"""
    return str(uuid4())


class TestVectorStoreV2:
    """测试 VectorStoreV2 类"""
    
    def test_add_and_query(self):
        """测试添加和查询"""
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = os.path.join(temp_dir, "docs.db")
            qdrant_path = os.path.join(temp_dir, "qdrant")
            
            doc_store = MarkdownDocumentStore(db_path=db_path)
            vector_store = VectorStoreV2(
                collection_name="test_collection",
                doc_store=doc_store,
                vector_size=128,
                qdrant_path=qdrant_path,
            )
            
            file_id = "test-doc-001"
            content = "# Introduction\n\nThis is the introduction section.\n\n# Main Content\n\nThis is the main content section."
            doc_store.store_document(file_id, content, {"file_name": "test.md"})
            
            node_id1, node_id2 = make_uuid(), make_uuid()
            
            nodes = [
                NodeChunk(
                    node_id=node_id1,
                    file_id=file_id,
                    char_start=0,
                    char_end=40,
                    node_type="text",
                    breadcrumb="Introduction",
                ),
                NodeChunk(
                    node_id=node_id2,
                    file_id=file_id,
                    char_start=42,
                    char_end=len(content),
                    node_type="text",
                    breadcrumb="Main Content",
                ),
            ]
            
            vectors = [
                list(np.random.randn(128).astype(float)),
                list(np.random.randn(128).astype(float)),
            ]
            
            node_ids = vector_store.add(nodes, vectors)
            assert len(node_ids) == 2
            
            query_vector = list(np.random.randn(128).astype(float))
            results = vector_store.query(vector=query_vector, limit=5)
            assert len(results) == 2
            
            vector_store.close()
            doc_store.close()
    
    def test_query_with_content(self):
        """测试查询并获取切片内容"""
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = os.path.join(temp_dir, "docs.db")
            qdrant_path = os.path.join(temp_dir, "qdrant")
            
            doc_store = MarkdownDocumentStore(db_path=db_path)
            vector_store = VectorStoreV2(
                collection_name="test_collection",
                doc_store=doc_store,
                vector_size=128,
                qdrant_path=qdrant_path,
            )
            
            file_id = "test-doc-001"
            content = "# Introduction\n\nThis is the introduction section."
            doc_store.store_document(file_id, content, {"file_name": "test.md"})
            
            node_id = make_uuid()
            
            node = NodeChunk(
                node_id=node_id,
                file_id=file_id,
                char_start=0,
                char_end=40,
                node_type="text",
                breadcrumb="Introduction",
            )
            
            vector = list(np.random.randn(128).astype(float))
            vector_store.add([node], [vector])
            
            query_vector = list(np.random.randn(128).astype(float))
            results = vector_store.query(vector=query_vector, limit=1, include_content=True)
            
            assert len(results) == 1
            assert results[0].node_id == node_id
            assert results[0].content == content[0:40]
            
            vector_store.close()
            doc_store.close()
    
    def test_filter_by_file_id(self):
        """测试按文件ID过滤"""
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = os.path.join(temp_dir, "docs.db")
            qdrant_path = os.path.join(temp_dir, "qdrant")
            
            doc_store = MarkdownDocumentStore(db_path=db_path)
            vector_store = VectorStoreV2(
                collection_name="test_collection",
                doc_store=doc_store,
                vector_size=128,
                qdrant_path=qdrant_path,
            )
            
            file_id = "test-doc-001"
            content = "# Introduction"
            doc_store.store_document(file_id, content, {"file_name": "test.md"})
            
            node_id1, node_id2 = make_uuid(), make_uuid()
            
            nodes = [
                NodeChunk(node_id=node_id1, file_id=file_id, char_start=0, char_end=10),
                NodeChunk(node_id=node_id2, file_id="other-file", char_start=0, char_end=10),
            ]
            
            vectors = [list(np.random.randn(128).astype(float)) for _ in range(2)]
            vector_store.add(nodes, vectors)
            
            results = vector_store.query(file_id=file_id, limit=10)
            assert len(results) == 1
            assert results[0].file_id == file_id
            
            vector_store.close()
            doc_store.close()
    
    def test_count(self):
        """测试计数"""
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = os.path.join(temp_dir, "docs.db")
            qdrant_path = os.path.join(temp_dir, "qdrant")
            
            doc_store = MarkdownDocumentStore(db_path=db_path)
            vector_store = VectorStoreV2(
                collection_name="test_collection",
                doc_store=doc_store,
                vector_size=128,
                qdrant_path=qdrant_path,
            )
            
            file_id = "test-doc-001"
            content = "# Introduction"
            doc_store.store_document(file_id, content, {"file_name": "test.md"})
            
            assert vector_store.count() == 0
            
            nodes = [
                NodeChunk(node_id=make_uuid(), file_id=file_id)
                for _ in range(3)
            ]
            vectors = [list(np.random.randn(128).astype(float)) for _ in range(3)]
            vector_store.add(nodes, vectors)
            
            assert vector_store.count() == 3
            
            vector_store.close()
            doc_store.close()


class TestNodeChunk:
    """测试 NodeChunk 数据类"""
    
    def test_to_payload(self):
        """测试生成 payload"""
        node = NodeChunk(
            node_id="test-node",
            file_id="test-file",
            char_start=10,
            char_end=50,
            node_type="text",
            breadcrumb="Title > Section",
            depth=2,
            heading_path=["Title", "Section"],
            block_index=0,
            total_blocks=5,
            block_type="text",
            importance_score=1.5,
        )
        
        payload = node.to_payload()
        
        # node_id 作为 Qdrant point ID，不写入 payload
        assert "node_id" not in payload
        assert payload["file_id"] == "test-file"
        assert payload["char_start"] == 10
        assert payload["char_end"] == 50
        assert payload["node_type"] == "text"
        assert payload["breadcrumb"] == "Title > Section"
        assert payload["depth"] == 2
        assert payload["heading_path"] == ["Title", "Section"]
    
    def test_from_payload(self):
        """测试从 payload 创建"""
        payload = {
            "node_id": "from-payload-node",
            "file_id": "from-payload-file",
            "char_start": 100,
            "char_end": 200,
            "node_type": "table",
            "breadcrumb": "Table Section",
            "depth": 1,
            "heading_path": ["Table Section"],
        }
        
        node = NodeChunk.from_payload(payload)
        
        assert node.node_id == "from-payload-node"
        assert node.file_id == "from-payload-file"
        assert node.char_start == 100
        assert node.char_end == 200
        assert node.node_type == "table"
    
    def test_from_node_text_node(self):
        """测试从 TextNode 创建"""
        class MockLocation:
            start_offset = 50
            end_offset = 150
        
        class MockTextNode:
            node_id = "mock-text-node"
            location = MockLocation()
            breadcrumb = "Header > SubHeader"
            depth = 2
            overlap_prefix = "prefix"
            overlap_suffix = "suffix"
        
        mock_node = MockTextNode()
        mock_node.__class__.__name__ = "TextNode"
        
        node_chunk = NodeChunk.from_node(
            node=mock_node,
            file_id="mock-file",
            block_index=0,
            total_blocks=3,
        )
        
        assert node_chunk.node_id == "mock-text-node"
        assert node_chunk.file_id == "mock-file"
        assert node_chunk.char_start == 50
        assert node_chunk.char_end == 150
        assert node_chunk.node_type == "text"
        assert node_chunk.heading_path == ["Header", "SubHeader"]
    
    def test_from_node_table_node(self):
        """测试从 TableNode 创建"""
        class MockLocation:
            start_offset = 0
            end_offset = 100
        
        class MockTableNode:
            node_id = "mock-table-node"
            location = MockLocation()
            breadcrumb = "Table Section"
            depth = 1
        
        mock_node = MockTableNode()
        mock_node.__class__.__name__ = "TableNode"
        
        node_chunk = NodeChunk.from_node(
            node=mock_node,
            file_id="mock-file",
        )
        
        assert node_chunk.node_type == "table"
        assert node_chunk.block_type == "table"
    
    def test_from_node_image_node(self):
        """测试从 ImageNode 创建"""
        class MockLocation:
            start_offset = 0
            end_offset = 50
        
        class MockImageNode:
            node_id = "mock-image-node"
            location = MockLocation()
            breadcrumb = ""
            depth = 0
            image_path = "data:image/webp;base64,xxx"
            alt_text = "test image"
            caption = "test caption"
            width = 100
            height = 100
        
        mock_node = MockImageNode()
        mock_node.__class__.__name__ = "ImageNode"
        
        node_chunk = NodeChunk.from_node(
            node=mock_node,
            file_id="mock-file",
        )
        
        assert node_chunk.node_type == "image"
        assert node_chunk.block_type == "image"
        assert len(node_chunk.images) == 1
        assert node_chunk.images[0]["alt_text"] == "test image"


class TestSharedClient:
    """本地 Qdrant 同一存储目录只允许一个 client 实例。

    回归用例：一个进程要访问多个集合时，必须复用同一个 QdrantClient，
    否则第二个集合会抛 "Storage folder ... is already accessed by another
    instance of Qdrant client"。
    """

    def test_two_collections_share_one_client(self):
        """同一 client 可承载多个集合。"""
        from qdrant_client import QdrantClient

        with tempfile.TemporaryDirectory() as temp_dir:
            doc_store = MarkdownDocumentStore(
                db_path=os.path.join(temp_dir, "docs.db")
            )
            client = QdrantClient(path=os.path.join(temp_dir, "qdrant"))

            store_a = VectorStoreV2(
                collection_name="coll_a", doc_store=doc_store,
                vector_size=8, client=client,
            )
            store_b = VectorStoreV2(
                collection_name="coll_b", doc_store=doc_store,
                vector_size=8, client=client,
            )

            content = "hello world content for both collections"
            doc_store.store_document("f1", content, {"file_name": "f1.md"})

            vector = [0.1] * 8
            store_a.add([NodeChunk(node_id=make_uuid(), file_id="f1",
                                   char_start=0, char_end=10)], [vector])
            store_b.add([NodeChunk(node_id=make_uuid(), file_id="f1",
                                   char_start=0, char_end=10)], [vector])

            assert store_a.count() == 1
            assert store_b.count() == 1
            assert store_a.client is store_b.client

            store_a.close()
            # 复用外部 client 时不应被关闭，其他集合仍可用
            assert store_b.count() == 1
            client.close()
            doc_store.close()

    def test_second_client_on_same_path_fails(self):
        """不共享 client 时，第二个集合确实会失败——这是修复前的症状。

        注意：这里用裸 ``except`` 而不是 ``pytest.raises``。``pytest.raises``
        会把异常 traceback 一直保留到用例结束，其中引用着半构造的
        ``QdrantLocal``（已打开锁文件句柄），导致 Windows 上临时目录删不掉，
        报出与被测逻辑无关的 ``PermissionError``。
        """
        with tempfile.TemporaryDirectory() as temp_dir:
            qdrant_path = os.path.join(temp_dir, "qdrant")
            doc_store = MarkdownDocumentStore(
                db_path=os.path.join(temp_dir, "docs.db")
            )
            first = VectorStoreV2(
                collection_name="coll_a", doc_store=doc_store,
                vector_size=8, qdrant_path=qdrant_path,
            )

            raised = False
            try:
                VectorStoreV2(
                    collection_name="coll_b", doc_store=doc_store,
                    vector_size=8, qdrant_path=qdrant_path,
                )
            except Exception:
                raised = True

            assert raised, "同一路径上的第二个 QdrantClient 应当失败"

            first.close()
            doc_store.close()
            gc.collect()

    def test_owned_client_is_closed(self):
        """自建 client 时 close() 必须真正关闭。"""
        with tempfile.TemporaryDirectory() as temp_dir:
            doc_store = MarkdownDocumentStore(
                db_path=os.path.join(temp_dir, "docs.db")
            )
            store = VectorStoreV2(
                collection_name="owned", doc_store=doc_store,
                vector_size=8, qdrant_path=os.path.join(temp_dir, "qdrant"),
            )
            assert store._owns_client is True
            store.close()
            doc_store.close()

    def test_payload_indexes_only_in_server_mode(self):
        """本地模式跳过 payload 索引（本地 Qdrant 不支持，只会告警）。"""
        from src.vector_store_v2 import PAYLOAD_INDEX_FIELDS

        with tempfile.TemporaryDirectory() as temp_dir:
            doc_store = MarkdownDocumentStore(
                db_path=os.path.join(temp_dir, "docs.db")
            )
            store = VectorStoreV2(
                collection_name="no_idx", doc_store=doc_store,
                vector_size=8, qdrant_path=os.path.join(temp_dir, "qdrant"),
            )
            # 本地模式下 qdrant_url 为空，_ensure_payload_indexes 应直接返回
            assert store.qdrant_url is None
            info = store.client.get_collection("no_idx")
            assert not (info.payload_schema or {}), "本地模式不应有 payload 索引"
            assert set(PAYLOAD_INDEX_FIELDS) == {
                "file_id", "node_type", "block_type", "importance_score"
            }
            store.close()
            doc_store.close()


class TestDropCollection:
    """换嵌入维度后必须能删掉集合本身（clear 不够）。

    Qdrant 本地模式把集合配置（含向量维度）存在 ``<path>/meta.json`` 里，
    ``clear`` 只删点，配置仍在，因此换维度后依旧打不开。
    """

    def test_drop_removes_collection_so_new_dim_works(self):
        from src.vector_store_v2 import drop_collection

        # ignore_cleanup_errors: Qdrant 本地模式的 close() 只释放锁文件，不关闭各集合的
        # sqlite 连接；本用例又"删集合 + 重建"，删除旧文件后残留句柄会让 Windows 上的
        # 临时目录清理报 PermissionError。这是 qdrant-client 的行为，与被测逻辑无关。
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp_dir:
            qdrant_path = os.path.join(temp_dir, "qdrant")
            doc_store = MarkdownDocumentStore(
                db_path=os.path.join(temp_dir, "docs.db")
            )

            old = VectorStoreV2(
                collection_name="dim_swap", doc_store=doc_store,
                vector_size=8, qdrant_path=qdrant_path,
            )
            old.add(
                [NodeChunk(node_id=make_uuid(), file_id="f", char_start=0, char_end=5)],
                [[1.0] + [0.0] * 7],
            )
            assert old.count() == 1
            old.close()
            # Qdrant 本地模式的 close() 不关闭各集合的 sqlite 连接；不把这些对象真正
            # 回收掉，delete_collection 在 Windows 上删不掉 storage.sqlite，
            # 于是重建集合时会读到**旧数据**（count 仍为 1）。
            del old
            gc.collect()

            # 维度不同 -> 打不开
            with pytest.raises(ValueError, match="向量维度"):
                VectorStoreV2(
                    collection_name="dim_swap", doc_store=doc_store,
                    vector_size=4, qdrant_path=qdrant_path,
                )

            # 删掉集合本身后就能用新维度重建
            assert drop_collection("dim_swap", qdrant_path=qdrant_path) is True
            rebuilt = VectorStoreV2(
                collection_name="dim_swap", doc_store=doc_store,
                vector_size=4, qdrant_path=qdrant_path,
            )
            assert rebuilt.count() == 0
            rebuilt.close()
            doc_store.close()
            gc.collect()

    def test_clear_alone_is_not_enough(self):
        """回归：只 clear 不 drop 时，换维度仍然打不开。"""
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp_dir:
            qdrant_path = os.path.join(temp_dir, "qdrant")
            doc_store = MarkdownDocumentStore(
                db_path=os.path.join(temp_dir, "docs.db")
            )
            store = VectorStoreV2(
                collection_name="keep_cfg", doc_store=doc_store,
                vector_size=8, qdrant_path=qdrant_path,
            )
            store.clear()
            store.close()

            with pytest.raises(ValueError, match="向量维度"):
                VectorStoreV2(
                    collection_name="keep_cfg", doc_store=doc_store,
                    vector_size=4, qdrant_path=qdrant_path,
                )
            doc_store.close()

    def test_drop_missing_collection_returns_false(self):
        from src.vector_store_v2 import drop_collection

        with tempfile.TemporaryDirectory() as temp_dir:
            assert drop_collection(
                "never_existed", qdrant_path=os.path.join(temp_dir, "qdrant")
            ) is False
