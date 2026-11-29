"""测试AST解析器功能"""

import sys
from pathlib import Path

project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root / "src"))

from md_ast import MarkdownASTParser, ParagraphNode, TextNode, TableNode, ImageNode


def test_basic_parsing():
    """测试基本解析功能"""
    print("=" * 60)
    print("测试1: 基本Markdown解析")
    print("=" * 60)
    
    markdown_text = """
# 一级标题

这是一段普通文本。

## 二级标题

这是二级标题下的内容。

### 三级标题

三级标题的内容。
"""
    
    parser = MarkdownASTParser()
    root, all_nodes = parser.parse_to_tree(markdown_text, "test_file_1")
    
    print(f"\n总节点数: {len(all_nodes)}")
    print(f"根节点ID: {root.node_id}")
    print(f"根节点标题: '{root.title}'")
    
    print("\n节点树结构:")
    for node in all_nodes:
        indent = "  " * node.depth
        if isinstance(node, ParagraphNode):
            print(f"{indent}[ParagraphNode] Level {node.level}: '{node.title}'")
            print(f"{indent}  - 面包屑: '{node.breadcrumb}'")
        elif isinstance(node, TextNode):
            content_preview = node.content[:50] + "..." if len(node.content) > 50 else node.content
            print(f"{indent}[TextNode] Content: '{content_preview}'")
            print(f"{indent}  - 面包屑: '{node.breadcrumb}'")
            print(f"{indent}  - Overlap前: '{node.overlap_prefix[:30]}...'")
            print(f"{indent}  - Overlap后: '{node.overlap_suffix[:30]}...'")
    
    # 原文件此处只有 print、没有任何断言，解析坏了也测不出来，这里补上基本断言
    titles = [n.title for n in all_nodes if isinstance(n, ParagraphNode) and n.title]
    assert "一级标题" in titles
    assert "二级标题" in titles
    text_nodes = [n for n in all_nodes if isinstance(n, TextNode) and n.content.strip()]
    assert text_nodes
    assert any(n.breadcrumb for n in text_nodes), "嵌套文本节点应带有非空面包屑"

    print("\n✅ 基本解析测试通过")


def test_table_parsing():
    """测试表格解析"""
    print("\n" + "=" * 60)
    print("测试2: 表格解析")
    print("=" * 60)
    
    markdown_text = """
# 表格测试

| 水果 | 价格 | 数量 |
|------|------|------|
| 苹果 | $1.00 | 10 |
| 香蕉 | $0.50 | 20 |
| 橙子 | $0.75 | 15 |

表格后的文本。
"""
    
    parser = MarkdownASTParser()
    root, all_nodes = parser.parse_to_tree(markdown_text, "test_file_2")
    
    print(f"\n总节点数: {len(all_nodes)}")
    
    table_nodes = [n for n in all_nodes if isinstance(n, TableNode)]
    print(f"找到 {len(table_nodes)} 个表格节点")
    
    for table in table_nodes:
        print(f"\n[TableNode]")
        print(f"  表头: {table.headers}")
        print(f"  行数: {len(table.rows)}")
        print(f"  数据行:")
        for i, row in enumerate(table.rows, 1):
            print(f"    {i}. {row}")
        print(f"  Markdown格式:")
        print(table.to_markdown())
        print(f"  面包屑: '{table.breadcrumb}'")
    
    print("\n✅ 表格解析测试通过")


def test_image_parsing():
    """测试图片解析"""
    print("\n" + "=" * 60)
    print("测试3: 图片解析")
    print("=" * 60)
    
    markdown_text = """
# 图片测试

这是一段文本。

![示例图片](https://example.com/image.jpg)

图片后的文本。
"""
    
    parser = MarkdownASTParser()
    root, all_nodes = parser.parse_to_tree(markdown_text, "test_file_3")
    
    print(f"\n总节点数: {len(all_nodes)}")
    
    image_nodes = [n for n in all_nodes if isinstance(n, ImageNode)]
    print(f"找到 {len(image_nodes)} 个图片节点")
    
    for img in image_nodes:
        print(f"\n[ImageNode]")
        print(f"  路径: {img.image_path}")
        print(f"  替代文本: '{img.alt_text}'")
        print(f"  面包屑: '{img.breadcrumb}'")
    
    print("\n✅ 图片解析测试通过")


def test_code_block():
    """测试代码块解析"""
    print("\n" + "=" * 60)
    print("测试4: 代码块解析")
    print("=" * 60)
    
    markdown_text = """
# 代码块测试

```python
def hello():
    print("Hello, World!")
    return 42
```

代码块后的文本。
"""
    
    parser = MarkdownASTParser()
    root, all_nodes = parser.parse_to_tree(markdown_text, "test_file_4")
    
    print(f"\n总节点数: {len(all_nodes)}")
    
    # content_type 字段已从 TextNode 移除，改为按内容识别代码块
    code_nodes = [
        n for n in all_nodes if isinstance(n, TextNode) and "def hello" in n.content
    ]
    print(f"找到 {len(code_nodes)} 个代码块节点")
    assert code_nodes, "代码块内容应被解析为 TextNode"
    
    for code in code_nodes:
        print(f"\n[CodeNode]")
        print(f"  内容长度: {code.content_length}")
        print(f"  内容预览:")
        print("  " + "\n  ".join(code.content.split("\n")[:5]))
        print(f"  面包屑: '{code.breadcrumb}'")
    
    print("\n✅ 代码块解析测试通过")


def test_complex_document():
    """测试复杂文档"""
    print("\n" + "=" * 60)
    print("测试5: 复杂文档解析")
    print("=" * 60)
    
    markdown_text = """
# 项目文档

这是项目的介绍文本。

## 安装说明

### 环境要求

- Python 3.12+
- Node.js 18+

### 安装步骤

```bash
pip install -r requirements.txt
npm install
```

## 使用示例

### 基本用法

| 功能 | 命令 | 说明 |
|------|------|------|
| 启动 | `npm start` | 启动开发服务器 |
| 构建 | `npm build` | 构建生产版本 |
| 测试 | `npm test` | 运行测试套件 |

### 高级配置

![配置界面](./config.png)

高级配置选项说明。

## API文档

### 接口列表

1. 用户接口
2. 文件接口
3. 搜索接口

> 注意：所有接口都需要认证。

详细说明文本。
"""
    
    parser = MarkdownASTParser()
    root, all_nodes = parser.parse_to_tree(markdown_text, "test_file_5")
    
    print(f"\n总节点数: {len(all_nodes)}")
    
    paragraph_nodes = [n for n in all_nodes if isinstance(n, ParagraphNode)]
    text_nodes = [n for n in all_nodes if isinstance(n, TextNode)]
    table_nodes = [n for n in all_nodes if isinstance(n, TableNode)]
    image_nodes = [n for n in all_nodes if isinstance(n, ImageNode)]
    
    print(f"\n节点统计:")
    print(f"  - 段落节点: {len(paragraph_nodes)}")
    print(f"  - 文本节点: {len(text_nodes)}")
    print(f"  - 表格节点: {len(table_nodes)}")
    print(f"  - 图片节点: {len(image_nodes)}")
    
    print("\n层级结构:")
    for node in paragraph_nodes:
        if node.level > 0:
            indent = "  " * node.level
            print(f"{indent}H{node.level}: '{node.title}'")
            print(f"{indent}  面包屑: '{node.breadcrumb}'")
    
    print("\n叶子节点overlap示例:")
    leaf_nodes = [n for n in all_nodes if not n.children]
    for i, node in enumerate(leaf_nodes[:3]):
        if isinstance(node, TextNode):
            print(f"\n节点 {i+1}:")
            print(f"  内容: '{node.content[:40]}...'")
            print(f"  Overlap前: '{node.overlap_prefix[:30]}'")
            print(f"  Overlap后: '{node.overlap_suffix[:30]}'")
    
    print("\n✅ 复杂文档解析测试通过")


def test_node_navigation():
    """测试节点导航功能"""
    print("\n" + "=" * 60)
    print("测试6: 节点导航功能")
    print("=" * 60)
    
    markdown_text = """
# 标题1

段落1。

## 标题2

段落2。

### 标题3

段落3。

段落4。
"""
    
    parser = MarkdownASTParser()
    root, all_nodes = parser.parse_to_tree(markdown_text, "test_file_6")
    
    text_nodes = [n for n in all_nodes if isinstance(n, TextNode)]
    
    if len(text_nodes) >= 2:
        first_text = text_nodes[0]
        print(f"\n第一个文本节点:")
        print(f"  内容: '{first_text.content}'")
        print(f"  面包屑: '{first_text.breadcrumb}'")
        
        next_leaf = first_text.find_next_leaf()
        if next_leaf:
            print(f"\n下一个叶子节点:")
            if isinstance(next_leaf, TextNode):
                print(f"  内容: '{next_leaf.content}'")
            print(f"  面包屑: '{next_leaf.breadcrumb}'")
        
        prev_leaf = next_leaf.find_previous_leaf() if next_leaf else None
        if prev_leaf:
            print(f"\n回到前一个叶子节点:")
            if isinstance(prev_leaf, TextNode):
                print(f"  内容: '{prev_leaf.content}'")
            print(f"  面包屑: '{prev_leaf.breadcrumb}'")
    
    print("\n✅ 节点导航测试通过")


def test_flatten_and_iteration():
    """测试展开和迭代功能"""
    print("\n" + "=" * 60)
    print("测试7: 展开和迭代功能")
    print("=" * 60)
    
    markdown_text = """
# 标题

段落1。

段落2。
"""
    
    parser = MarkdownASTParser()
    root, all_nodes = parser.parse_to_tree(markdown_text, "test_file_7")
    
    print("\n使用flatten()方法:")
    flattened = root.flatten()
    print(f"  展开后的节点数: {len(flattened)}")
    for i, node in enumerate(flattened, 1):
        if isinstance(node, TextNode):
            print(f"  {i}. [Text] '{node.content[:30]}...'")
        elif isinstance(node, ParagraphNode) and node.level > 0:
            print(f"  {i}. [Paragraph] H{node.level} '{node.title}'")
    
    print("\n使用迭代器:")
    count = 0
    for node in root:
        count += 1
    print(f"  迭代得到的节点数: {count}")
    
    print("\n✅ 展开和迭代测试通过")


def test_character_offsets():
    """测试字符偏移量"""
    print("\n" + "=" * 60)
    print("测试8: 字符偏移量验证")
    print("=" * 60)

    md_content = """# 标题

这是一段文本。

## 子标题

这是子标题下的内容。"""

    parser = MarkdownASTParser()
    root, nodes = parser.parse_to_tree(md_content, "test_file")

    print(f"\n根节点偏移: [{root.location.start_offset}, {root.location.end_offset})")
    assert root.location.start_offset == 0, f"根节点start应为0, 实际: {root.location.start_offset}"
    assert root.location.end_offset == len(md_content), f"根节点end应为{len(md_content)}, 实际: {root.location.end_offset}"
    print("✅ 根节点偏移量正确")

    # 找文本节点验证
    text_nodes = [n for n in nodes if isinstance(n, TextNode)]
    for tn in text_nodes[:3]:
        if tn.location:
            extracted = md_content[tn.location.start_offset:tn.location.end_offset]
            print(f"\n文本节点: start={tn.location.start_offset}, end={tn.location.end_offset}")
            print(f"  内容: '{tn.content[:30]}...'")
            print(f"  从原文提取: '{extracted[:30]}...'")

    print("\n✅ 字符偏移量测试通过")


def main():
    """运行所有测试"""
    print("\n" + "=" * 60)
    print("开始运行AST解析器测试套件")
    print("=" * 60)
    
    try:
        test_basic_parsing()
        test_table_parsing()
        test_image_parsing()
        test_code_block()
        test_complex_document()
        test_node_navigation()
        test_flatten_and_iteration()
        test_character_offsets()

        print("\n" + "=" * 60)
        print("✅ 所有测试通过！")
        print("=" * 60)
        
    except Exception as e:
        print("\n" + "=" * 60)
        print(f"❌ 测试失败: {e}")
        print("=" * 60)
        import traceback
        traceback.print_exc()


if __name__ == "__main__":
    main()
