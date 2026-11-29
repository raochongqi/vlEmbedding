"""文件转换模块

提供文件类型转换功能。
"""
import os
import io
import base64
import tempfile
import logging
import gc
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any
from uuid import uuid4

from .utils import convert_to_webp


class SupportedFileType(StrEnum):
    """支持的文件类型"""
    PDF = "pdf"
    MD = "md"
    XLSX = "xlsx"
    XLS = "xls"
    DOCX = "docx"
    IMAGE = "image"


@dataclass
class FileMeta:
    """文件元数据"""
    file_name: str | None
    as_type: SupportedFileType
    file_id: str


class FileTransformer:
    """文件转换为Markdown格式
    
    支持的类型：
    - pdf
    - md
    - xlsx
    - xls
    - docx
    - image
    """
    
    def __init__(
        self, file: bytes, file_name: str,file_id: str, as_type: SupportedFileType | None = None
    ):
        if isinstance(file, bytes):
            self.file_content = file
        else:
            raise ValueError("需要提供Bytes对象作为文件内容")
        self.file_name = file_name
        self.as_type = as_type or self.infer_type()
        self.file_meta = FileMeta(
            file_name=file_name, as_type=self.as_type, file_id=file_id
        )
    
    def to_markdown(self) -> str:
        """转换文件为Markdown格式
        
        Returns:
            Markdown 内容字符串
        """
        match self.as_type:
            case SupportedFileType.PDF:
                from pymupdf4llm import to_markdown
                import pymupdf
                
                temp_file_path = None
                try:
                    with tempfile.NamedTemporaryFile(delete=False, suffix=".pdf") as tempFile:
                        temp_file_path = tempFile.name
                        tempFile.write(self.file_content)
                    
                    doc = pymupdf.open(temp_file_path)
                    result = to_markdown(doc, embed_images=True)
                    doc.close()
                finally:
                    if temp_file_path and os.path.exists(temp_file_path):
                        os.unlink(temp_file_path)
            case SupportedFileType.MD:
                result = self.file_content.decode("utf-8")
            case SupportedFileType.XLSX:
                result = self._transform_xlsx2md(True)
            case SupportedFileType.XLS:
                result = self._transform_xlsx2md(False)
            case SupportedFileType.DOCX:
                import mammoth
                import markdownify
                
                with io.BytesIO(self.file_content) as docx_file:
                    result = mammoth.convert_to_html(
                        docx_file,
                        convert_image=mammoth.images.img_element(
                            self._transform_docx2md_helper
                        ),
                    )
                    html = result.value
                
                result = markdownify.markdownify(html, heading_style="ATX")
            case SupportedFileType.IMAGE:
                raw_base64 = base64.b64encode(self.file_content).decode("utf-8")
                webp_base64, webp_mime = convert_to_webp(raw_base64)
                result = f"![image](data:{webp_mime};base64,{webp_base64})"
            case _:
                raise ValueError(f"不受支持的文件类型: {self.as_type}")
        return result
    
    def _transform_xlsx2md(self, is_xlsx: bool) -> str:
        """转换xlsx文件为Markdown格式"""
        from xl2md import ExcelToMarkdownConverter, ConverterOptions
        
        suffix = ".xlsx" if is_xlsx else ".xls"
        with tempfile.NamedTemporaryFile(
            suffix=suffix, delete_on_close=False
        ) as tempFile:
            temp_file_name = tempFile.name
            tempFile.write(self.file_content)
            options = ConverterOptions(
                out_dir=tempfile.gettempdir(),
                overwrite=True,
                include_index=True,
                index_label="Row ID",
                log_level=logging.ERROR,
                engine="openpyxl" if is_xlsx else "xlrd",
            )
            
            try:
                converter = ExcelToMarkdownConverter(temp_file_name, options=options)
                converter.convert()
                
                md_files = sorted(
                    Path(tempfile.gettempdir()).glob(f"{Path(temp_file_name).stem}*.md")
                )
                
                separator = "\n\n---\n\n"
                result = (
                    separator.join(f.read_text(encoding="utf-8") for f in md_files)
                    if md_files
                    else ""
                )
            finally:
                gc.collect()
                for f in md_files:
                    f.unlink()
        
        return result
    
    def _transform_docx2md_helper(self, image: Any) -> dict:
        """将图片转换为 base64 内嵌格式"""
        with image.open() as image_bytes:
            encoded_src = base64.b64encode(image_bytes.read()).decode("ascii")
        return {"src": f"data:{image.content_type};base64,{encoded_src}"}
    
    def infer_type(self) -> SupportedFileType:
        """根据文件名推断文件类型"""
        file_suffix = self.file_name.split(".")[-1]
        match file_suffix:
            case "pdf":
                return SupportedFileType.PDF
            case "md":
                return SupportedFileType.MD
            case "xlsx":
                return SupportedFileType.XLSX
            case "xls":
                return SupportedFileType.XLS
            case "docx":
                return SupportedFileType.DOCX
            case "jpg"|"jpeg"|"png"|"webp"|"bmp":
                return SupportedFileType.IMAGE
            case _:
                raise ValueError(f"Unsupported file type: {file_suffix}")
