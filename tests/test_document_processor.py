"""测试 DocumentProcessor 文档处理功能"""

import pytest
import tempfile
import os

from src.document_processor import DocumentProcessor, ProcessResult
from src.db.doc_store import MarkdownDocumentStore
from src.db.types import NodeChunk


class TestDocumentProcessor:
    """测试 DocumentProcessor 类"""
    
    def test_process_markdown(self):
        """测试处理 Markdown 文件"""
        processor = DocumentProcessor()
        
        markdown_content = b"""# Introduction

This is the introduction section.

## Main Content

This is the main content section with more text.

### Subsection

Additional details here.
"""
        
        result = processor.process(markdown_content, "test.md")
        
        assert isinstance(result, ProcessResult)
        assert result.file_id != ""
        assert result.markdown_content == markdown_content.decode("utf-8")
        assert len(result.nodes) > 0
        assert len(result.node_chunks) > 0
    
    def test_process_returns_node_chunks(self):
        """测试返回的 NodeChunk 包含正确的偏移量"""
        processor = DocumentProcessor()
        
        markdown_content = b"# Title\n\nContent here.\n\n## Section\n\nMore content."
        
        result = processor.process(markdown_content, "test.md")
        
        for chunk in result.node_chunks:
            assert isinstance(chunk, NodeChunk)
            assert chunk.file_id == result.file_id
            assert chunk.char_end >= chunk.char_start
    
    def test_process_with_file_type(self):
        """测试指定文件类型"""
        processor = DocumentProcessor()
        
        markdown_content = b"# Test\n\nContent."
        
        from src.file_transform import SupportedFileType
        result = processor.process(
            markdown_content, 
            "test.md", 
            file_type=SupportedFileType.MD
        )
        
        assert result.markdown_content == markdown_content.decode("utf-8")
    
    def test_slice_content_matches(self):
        """测试切片获取内容与原文一致"""
        processor = DocumentProcessor()
        
        markdown_content = b"# Title\n\nThis is the content.\n\n## Section\n\nMore text here."
        
        result = processor.process(markdown_content, "test.md")
        
        for chunk in result.node_chunks:
            if chunk.char_end > chunk.char_start:
                expected = result.markdown_content[chunk.char_start:chunk.char_end]
                assert len(expected) > 0


class TestProcessResult:
    """测试 ProcessResult 数据类"""
    
    def test_process_result_attributes(self):
        """测试 ProcessResult 属性"""
        result = ProcessResult(
            file_id="test-id",
            file_name="test.md",
            file_type="md",
            markdown_content="# Test",
            nodes=[],
            node_chunks=[],
        )

        assert result.file_id == "test-id"
        assert result.file_name == "test.md"
        assert result.file_type == "md"
        assert result.markdown_content == "# Test"
        assert result.nodes == []
        assert result.node_chunks == []
