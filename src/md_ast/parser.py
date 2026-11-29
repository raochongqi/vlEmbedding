"""Markdown AST解析器 (重写版)

使用markdown-it-py的AST树构建自定义节点树，正确处理内联图片。
"""

from markdown_it import MarkdownIt
from markdown_it.tree import SyntaxTreeNode
from typing import List, Tuple
import logging

from .nodes import (
    BaseNode,
    ParagraphNode,
    TextNode,
    TableNode,
    ImageNode,
    NodeLocation,
    line_to_char_offset,
)

logger = logging.getLogger(__name__)


class MarkdownASTParser:
    """基于markdown-it-py AST树的解析器

    使用AST树而不是token流，更容易处理层级关系和内联元素。

    Attributes:
        md: markdown-it-py解析器实例
    """

    def __init__(self):
        """初始化解析器

        使用 'gfm-like' 预设，支持 GitHub 风格的 Markdown（表格、删除线、自动链接）。
        markdown-it-py 的合法预设为 commonmark / js-default / zero / gfm-like，
        其中 gfm-like 需要 linkify-it-py。
        """
        self.md = MarkdownIt("gfm-like")

    def _get_char_offsets(self, ast_node: SyntaxTreeNode, markdown_content: str) -> tuple:
        """获取AST节点的字符偏移范围

        将markdown-it-py的行号映射转换为原文本中的字符偏移。

        Args:
            ast_node: AST节点（需有map属性）
            markdown_content: 原始Markdown文本

        Returns:
            (start_char_offset, end_char_offset) 元组
        """
        if not hasattr(ast_node, 'map') or not ast_node.map:
            return (0, len(markdown_content))
        start_line = ast_node.map[0]
        end_line = ast_node.map[1]
        start_char = line_to_char_offset(markdown_content, start_line)
        end_char = line_to_char_offset(markdown_content, end_line)
        return (start_char, end_char)

    def parse_to_tree(
        self,
        markdown_content: str,
        file_id: str
    ) -> Tuple[ParagraphNode, List[BaseNode]]:
        """解析Markdown为自定义树结构

        Args:
            markdown_content: Markdown文本内容
            file_id: 文件ID

        Returns:
            (root_node, all_nodes) - 根节点和所有节点列表
        """
        tokens = self.md.parse(markdown_content)
        ast_tree = SyntaxTreeNode(tokens)

        root = ParagraphNode(title="", level=0)
        root.location = NodeLocation(
            file_id=file_id,
            node_id=root.node_id,
            start_offset=0,
            end_offset=len(markdown_content),
            depth=0
        )

        all_nodes = [root]

        heading_stack: List[ParagraphNode] = [root]

        self._process_ast_node_with_stack(
            ast_tree,
            heading_stack,
            file_id,
            markdown_content,
            all_nodes
        )

        return root, all_nodes

    def _process_ast_node_with_stack(
        self,
        ast_node: SyntaxTreeNode,
        heading_stack: List['ParagraphNode'],
        file_id: str,
        markdown_content: str,
        all_nodes: List[BaseNode]
    ) -> None:
        """使用栈处理AST节点，正确维护标题层级

        使用 match-case 统一分发 AST 节点类型。

        Args:
            ast_node: AST树节点
            heading_stack: 标题栈，栈顶是当前活跃的父节点
            file_id: 文件ID
            markdown_content: Markdown内容
            all_nodes: 所有节点列表
        """
        for child in ast_node.children:
            current_parent = heading_stack[-1]

            match child.type:
                case "heading":
                    self._process_heading_with_stack(child, heading_stack, file_id, markdown_content, all_nodes)

                case "paragraph":
                    self._process_paragraph(child, current_parent, file_id, markdown_content, all_nodes)

                case "table":
                    self._process_table(child, current_parent, file_id, markdown_content, all_nodes)

                case "fence" | "code_block":
                    self._process_code_block(child, current_parent, file_id, markdown_content, all_nodes)

                case "blockquote":
                    self._process_blockquote(child, current_parent, file_id, markdown_content, all_nodes)

                case "bullet_list" | "ordered_list":
                    self._process_list(child, current_parent, file_id, markdown_content, all_nodes)

                case "hr":
                    pass

                case _:
                    # 未识别的块级节点，提取文本内容作为 TextNode
                    self._process_as_text(child, current_parent, file_id, markdown_content, all_nodes)

    def _process_heading_with_stack(
        self,
        ast_node: SyntaxTreeNode,
        heading_stack: List['ParagraphNode'],
        file_id: str,
        markdown_content: str,
        all_nodes: List[BaseNode]
    ) -> None:
        """使用栈处理标题节点

        Args:
            ast_node: heading AST节点
            heading_stack: 标题栈
            file_id: 文件ID
            markdown_content: Markdown内容
            all_nodes: 所有节点列表
        """
        level = int(ast_node.tag[1])

        title_content = ""
        for child in ast_node.children:
            if child.type == "inline":
                title_content = child.content
                break

        while len(heading_stack) > 1 and heading_stack[-1].level >= level:
            heading_stack.pop()

        parent_node = heading_stack[-1]

        heading_node = ParagraphNode(
            title=title_content,
            level=level,
            parent=parent_node
        )

        start_offset, end_offset = self._get_char_offsets(ast_node, markdown_content)

        heading_node.location = NodeLocation(
            file_id=file_id,
            node_id=heading_node.node_id,
            start_offset=start_offset,
            end_offset=end_offset,
            depth=level
        )

        parent_node.add_child(heading_node)
        all_nodes.append(heading_node)

        heading_stack.append(heading_node)

        # self._process_ast_node_with_stack(ast_node, heading_stack, file_id, markdown_content, all_nodes)

    def _process_paragraph(
        self,
        ast_node: SyntaxTreeNode,
        parent_node: BaseNode,
        file_id: str,
        markdown_content: str,
        all_nodes: List[BaseNode]
    ) -> None:
        """处理段落节点

        Args:
            ast_node: paragraph AST节点
            parent_node: 父节点
            file_id: 文件ID
            markdown_content: Markdown内容
            all_nodes: 所有节点列表
        """
        for child in ast_node.children:
            if child.type == "inline":
                self._process_inline_content(
                    child,
                    parent_node,
                    file_id,
                    markdown_content,
                    all_nodes
                )

    def _extract_inline_text(self, node: SyntaxTreeNode) -> str:
        """递归提取 inline 节点的纯文本内容

        将所有非 image 的 inline 子节点（strong、em、code_inline 等）
        统一提取为文本，保留 code_inline 的反引号标记。

        Args:
            node: AST inline 子节点

        Returns:
            提取的文本内容
        """
        if node.type == "text":
            return node.content
        elif node.type == "code_inline":
            return f"`{node.content}`"
        elif node.type == "softbreak":
            return "\n"
        elif node.type == "hardbreak":
            return "\n"
        elif node.type == "html_inline":
            return node.content
        elif node.type == "image":
            # image 在 _process_inline_content 中单独处理，此处返回 alt 文本
            alt = node.attrs.get('alt', '') if node.attrs else ''
            return f"[图片: {alt}]" if alt else "[图片]"
        elif node.type == "link":
            # 递归提取链接文本，忽略 URL
            parts = []
            for child in node.children:
                parts.append(self._extract_inline_text(child))
            return "".join(parts)
        else:
            # strong、em、s、del 等格式节点：递归提取子节点
            if node.children:
                parts = []
                for child in node.children:
                    parts.append(self._extract_inline_text(child))
                return "".join(parts)
            # 无子节点的未知类型，尝试取 content
            return node.content if hasattr(node, 'content') and node.content else ""

    def _process_inline_content(
        self,
        ast_node: SyntaxTreeNode,
        parent_node: BaseNode,
        file_id: str,
        markdown_content: str,
        all_nodes: List[BaseNode]
    ) -> None:
        """处理inline内容，可能包含文本和图片混合

        遍历 inline 子节点，image 单独创建 ImageNode，
        其余所有节点（text、strong、em、code_inline 等）统一提取文本后合并为 TextNode。
        所有 inline 子节点使用父段落的字符偏移范围。

        Args:
            ast_node: inline AST节点
            parent_node: 父节点
            file_id: 文件ID
            markdown_content: Markdown内容
            all_nodes: 所有节点列表
        """
        # 使用父段落的字符偏移范围作为所有 inline 子节点的偏移
        parent_start, parent_end = self._get_char_offsets(ast_node, markdown_content)
        parent_depth = parent_node.depth + 1

        text_parts = []

        for child in ast_node.children:
            if child.type == "image":
                # 先把积攒的文本刷出为 TextNode
                if text_parts:
                    text_content = "".join(text_parts)
                    text_node = TextNode(
                        content=text_content,
                        parent=parent_node
                    )
                    text_node.location = NodeLocation(
                        file_id=file_id,
                        node_id=text_node.node_id,
                        start_offset=parent_start,
                        end_offset=parent_end,
                        depth=parent_depth
                    )
                    parent_node.add_child(text_node)
                    all_nodes.append(text_node)
                    text_parts = []

                # 创建 ImageNode
                image_src = child.attrs.get('src', '') if child.attrs else ''
                alt_text = child.attrs.get('alt', '') if child.attrs else ''

                image_node = ImageNode(
                    image_path=image_src,
                    alt_text=alt_text,
                    parent=parent_node
                )
                image_node.location = NodeLocation(
                    file_id=file_id,
                    node_id=image_node.node_id,
                    start_offset=parent_start,
                    end_offset=parent_end,
                    depth=parent_depth
                )
                parent_node.add_child(image_node)
                all_nodes.append(image_node)
            else:
                # 所有非 image 节点统一提取文本
                text = self._extract_inline_text(child)
                if text:
                    text_parts.append(text)

        # 刷出剩余文本
        if text_parts:
            text_content = "".join(text_parts)
            text_node = TextNode(
                content=text_content,
                parent=parent_node
            )
            text_node.location = NodeLocation(
                file_id=file_id,
                node_id=text_node.node_id,
                start_offset=parent_start,
                end_offset=parent_end,
                depth=parent_depth
            )
            parent_node.add_child(text_node)
            all_nodes.append(text_node)

    def _process_table(
        self,
        ast_node: SyntaxTreeNode,
        parent_node: BaseNode,
        file_id: str,
        markdown_content: str,
        all_nodes: List[BaseNode]
    ) -> None:
        """处理表格节点

        Args:
            ast_node: table AST节点
            parent_node: 父节点
            file_id: 文件ID
            markdown_content: Markdown内容
            all_nodes: 所有节点列表
        """
        headers = []
        rows = []

        for child in ast_node.children:
            if child.type == "thead":
                for row in child.children:
                    if row.type == "tr":
                        header_row = []
                        for cell in row.children:
                            if cell.type in ["th", "td"]:
                                for inline in cell.children:
                                    if inline.type == "inline":
                                        header_row.append(inline.content)
                        if header_row:
                            headers = header_row

            elif child.type == "tbody":
                for row in child.children:
                    if row.type == "tr":
                        data_row = []
                        for cell in row.children:
                            if cell.type in ["th", "td"]:
                                for inline in cell.children:
                                    if inline.type == "inline":
                                        data_row.append(inline.content)
                        if data_row:
                            rows.append(data_row)

        table_node = TableNode(
            headers=headers,
            rows=rows,
            parent=parent_node
        )

        start_offset, end_offset = self._get_char_offsets(ast_node, markdown_content)

        table_node.location = NodeLocation(
            file_id=file_id,
            node_id=table_node.node_id,
            start_offset=start_offset,
            end_offset=end_offset,
            depth=parent_node.depth + 1
        )

        parent_node.add_child(table_node)
        all_nodes.append(table_node)

    def _process_code_block(
        self,
        ast_node: SyntaxTreeNode,
        parent_node: BaseNode,
        file_id: str,
        markdown_content: str,
        all_nodes: List[BaseNode]
    ) -> None:
        """处理代码块节点

        Args:
            ast_node: fence/code_block AST节点
            parent_node: 父节点
            file_id: 文件ID
            markdown_content: Markdown内容
            all_nodes: 所有节点列表
        """
        code_content = ast_node.content if hasattr(ast_node, 'content') else ""

        text_node = TextNode(
            content=code_content,
            parent=parent_node
        )

        start_offset, end_offset = self._get_char_offsets(ast_node, markdown_content)

        text_node.location = NodeLocation(
            file_id=file_id,
            node_id=text_node.node_id,
            start_offset=start_offset,
            end_offset=end_offset,
            depth=parent_node.depth + 1
        )

        parent_node.add_child(text_node)
        all_nodes.append(text_node)

    def _process_blockquote(
        self,
        ast_node: SyntaxTreeNode,
        parent_node: BaseNode,
        file_id: str,
        markdown_content: str,
        all_nodes: List[BaseNode]
    ) -> None:
        """处理引用块节点

        Args:
            ast_node: blockquote AST节点
            parent_node: 父节点
            file_id: 文件ID
            markdown_content: Markdown内容
            all_nodes: 所有节点列表
        """
        for child in ast_node.children:
            if child.type == "paragraph":
                for inline in child.children:
                    if inline.type == "inline":
                        text_node = TextNode(
                            content=inline.content,
                            parent=parent_node
                        )

                        start_offset, end_offset = self._get_char_offsets(inline, markdown_content)

                        text_node.location = NodeLocation(
                            file_id=file_id,
                            node_id=text_node.node_id,
                            start_offset=start_offset,
                            end_offset=end_offset,
                            depth=parent_node.depth + 1
                        )

                        parent_node.add_child(text_node)
                        all_nodes.append(text_node)

    def _process_list(
        self,
        ast_node: SyntaxTreeNode,
        parent_node: BaseNode,
        file_id: str,
        markdown_content: str,
        all_nodes: List[BaseNode]
    ) -> None:
        """处理列表节点（无序列表和有序列表）

        Args:
            ast_node: bullet_list/ordered_list AST节点
            parent_node: 父节点
            file_id: 文件ID
            markdown_content: Markdown内容
            all_nodes: 所有节点列表
        """
        list_items = []
        for list_item in ast_node.children:
            if list_item.type == "list_item":
                item_text = self._extract_list_item_text(list_item)
                if item_text:
                    list_items.append(item_text)

        if list_items:
            list_content = "\n".join(list_items)

            text_node = TextNode(
                content=list_content,
                parent=parent_node
            )

            start_offset, end_offset = self._get_char_offsets(ast_node, markdown_content)

            text_node.location = NodeLocation(
                file_id=file_id,
                node_id=text_node.node_id,
                start_offset=start_offset,
                end_offset=end_offset,
                depth=parent_node.depth + 1
            )

            parent_node.add_child(text_node)
            all_nodes.append(text_node)

    def _extract_list_item_text(self, list_item: SyntaxTreeNode) -> str:
        """提取列表项的文本内容

        Args:
            list_item: list_item AST节点

        Returns:
            列表项文本
        """
        text_parts = []
        for child in list_item.children:
            if child.type == "paragraph":
                for inline in child.children:
                    if inline.type == "inline":
                        text_parts.append(inline.content)
            elif child.type == "bullet_list" or child.type == "ordered_list":
                for sub_item in child.children:
                    if sub_item.type == "list_item":
                        sub_text = self._extract_list_item_text(sub_item)
                        if sub_text:
                            text_parts.append("  " + sub_text)

        return "\n".join(text_parts) if text_parts else ""

    def _process_as_text(
        self,
        ast_node: SyntaxTreeNode,
        parent_node: BaseNode,
        file_id: str,
        markdown_content: str,
        all_nodes: List[BaseNode]
    ) -> None:
        """将未识别的块级节点作为文本处理

        递归提取节点内所有 inline 子节点的文本内容，
        合并为一个 TextNode。

        Args:
            ast_node: 未识别的 AST 节点
            parent_node: 父节点
            file_id: 文件ID
            markdown_content: Markdown内容
            all_nodes: 所有节点列表
        """
        text_parts = []
        self._collect_text_from_node(ast_node, text_parts)

        if text_parts:
            content = "\n".join(text_parts)
            start_offset, end_offset = self._get_char_offsets(ast_node, markdown_content)

            text_node = TextNode(
                content=content,
                parent=parent_node
            )

            text_node.location = NodeLocation(
                file_id=file_id,
                node_id=text_node.node_id,
                start_offset=start_offset,
                end_offset=end_offset,
                depth=parent_node.depth + 1
            )

            parent_node.add_child(text_node)
            all_nodes.append(text_node)

    def _collect_text_from_node(self, node: SyntaxTreeNode, text_parts: List[str]) -> None:
        """递归收集节点中的所有文本内容

        Args:
            node: AST 节点
            text_parts: 文本片段收集列表
        """
        if node.type == "inline":
            text = self._extract_inline_text(node)
            if text.strip():
                text_parts.append(text)
        else:
            for child in node.children:
                self._collect_text_from_node(child, text_parts)
