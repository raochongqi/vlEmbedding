"""文档向量化与检索 CLI —— REST API 的薄客户端。

架构（见 README「架构」一节）：CLI **不再**直接打开 Qdrant / 文档库 / 模型，而是调用
REST 服务（``web/backend``）。因为本地模式下 Qdrant 对存储目录是独占锁，
多一个直连的进程就多一个「already accessed by another instance」的坑。
代价是 CLI 需要 REST 在线。

服务地址取 ``EMBEDDING_API_URL``（默认 ``http://127.0.0.1:8001``），
也可用 ``--api-url`` 临时覆盖。

命令:
    add        添加文件到向量数据库（PDF/DOCX/XLSX/XLS/MD/图片）
    query      向量相似度查询（支持文本与图片）
    remove     按 file_id 删除文件：向量节点与原文一起删（完整绑定）
    info       查看集合、向量维度与文档存储信息
    clear      删除整个集合：向量、集合配置与该集合全部原文
    get-image  导出节点中的图片，便于人工核对
    list-docs  列出文档库中的文件

注意：这里**没有**节点级删除，也**没有**单独的「清空原文」。文件与原文是
绑定的，不存在只删一半的中间状态。
"""

from __future__ import annotations

import base64
import sys
from pathlib import Path

import click

from src.api_client import ApiClient, ApiError, get_api_url

#: 由 group 回调写入的 --api-url 覆盖值
_api_url_override: str | None = None


def configure_output_encoding() -> None:
    """输出被重定向时强制 UTF-8。

    Windows 上 Python 对**管道**默认使用本地代码页（中文机器上是 cp936），
    而 PowerShell 7 按 UTF-8 解码 —— 结果就是中文全变乱码。
    交互式终端不动它（终端自己知道该用什么编码）。
    """
    for stream in (sys.stdout, sys.stderr):
        if stream.isatty():
            continue
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


# 在模块加载时执行：`--help` / `--version` 这类 eager 选项会在 group 回调
# 之前就打印并退出，放进回调会让它们的输出漏掉编码修正。
configure_output_encoding()


def open_api() -> ApiClient:
    """构造一个指向目标服务的客户端（用完请 close）。"""
    return ApiClient(base_url=_api_url_override or get_api_url())


class _FriendlyGroup(click.Group):
    """把预期内的失败渲染成一行提示，而不是抛 traceback。

    覆盖两类：配置/维度类 ``ValueError``，以及 REST 调用失败 ``ApiError``
    （连不上、超时、4xx/5xx —— 服务端的 detail 已经在消息里了）。
    """

    def invoke(self, ctx: click.Context) -> object:
        try:
            return super().invoke(ctx)
        except (ValueError, ApiError) as error:
            raise click.ClickException(str(error)) from error


def common_options(func):
    """集合的公共选项（存储路径不再有——那是 REST 服务的事了）。"""
    return click.option(
        "-c", "--collection", default="default", help="集合名称"
    )(func)


@click.group(cls=_FriendlyGroup)
@click.option(
    "--api-url",
    default=None,
    help=f"REST 服务地址 (默认取 EMBEDDING_API_URL，当前: {get_api_url()})",
)
@click.version_option(version="0.3.0", prog_name="vl-embedding-cli")
def cli(api_url: str | None) -> None:
    """文档向量化与检索 CLI（REST 客户端）。"""
    global _api_url_override
    _api_url_override = api_url


@cli.command()
@click.argument("file_path", type=click.Path(exists=True))
@common_options
@click.option("-v", "--verbose", is_flag=True, help="详细输出")
def add(file_path: str, collection: str, verbose: bool) -> None:
    """添加文件到向量数据库。

    FILE_PATH: 要添加的文件路径
    """
    path = Path(file_path)

    with open_api() as api:
        if verbose:
            health = api.health()
            click.echo(f"服务地址:   {api.base_url}")
            click.echo(
                f"嵌入后端:   {health.get('backend')}（{health.get('vector_size')} 维）"
            )
            click.echo(f"集合名称:   {collection}")
            click.echo(f"Qdrant:     {health.get('qdrant')}")
            click.echo(f"文档存储:   {health.get('doc_store')}")

        click.echo(f"处理文件: {file_path}（大小 {path.stat().st_size} 字节）")

        done = api.upload_file(
            file_name=path.name,
            content=path.read_bytes(),
            collection=collection,
        )

        click.echo(
            f"✓ 已添加 {done.get('node_count', 0)} 个节点到集合 '{collection}'"
        )
        click.echo(f"  file_id: {done.get('file_id')}")


@cli.command()
@click.argument("text", required=False, default="")
@common_options
@click.option("-l", "--limit", default=5, help="返回数量")
@click.option(
    "-i", "--image", type=click.Path(exists=True), default=None, help="查询图片路径"
)
@click.option("--file-id", default=None, help="过滤文件 ID")
@click.option("--node-type", default=None, help="过滤节点类型 (text/table/image)")
@click.option(
    "--block-type", default=None, help="过滤块类型 (text/table/image/mixed)"
)
@click.option("--min-importance", type=float, default=None, help="最小重要性分数")
@click.option("--enhanced", is_flag=True, help="启用检索增强（类型加权 + 上下文扩展）")
@click.option(
    "--min-score", type=float, default=0.5, help="检索增强的最小相似度阈值（默认 0.5）"
)
@click.option("-v", "--verbose", is_flag=True, help="详细输出")
def query(
    text: str,
    collection: str,
    limit: int,
    image: str | None,
    file_id: str | None,
    node_type: str | None,
    block_type: str | None,
    min_importance: float | None,
    enhanced: bool,
    min_score: float,
    verbose: bool,
) -> None:
    """向量相似度查询。

    TEXT: 查询文本（可选，支持纯图片查询）

    加 --enhanced 走两阶段检索：先粗检索候选集，再按块类型与重要性重排，
    并附带相邻块上下文（此时 --node-type / --min-importance 不生效）。
    """
    if not text and not image:
        raise click.ClickException("请提供查询文本或图片路径")

    image_base64 = (
        base64.b64encode(Path(image).read_bytes()).decode() if image else None
    )

    with open_api() as api:
        if verbose:
            click.echo(f"服务地址:   {api.base_url}")
            click.echo(f"集合名称:   {collection}")
            click.echo(f"查询文本:   {text or '(无)'}")
            click.echo(f"查询图片:   {image or '(无)'}")
            click.echo(f"返回数量:   {limit}")
            click.echo(f"检索增强:   {'开' if enhanced else '关'}")

        click.echo("正在查询...")
        response = api.query(
            text=text or "",
            image_base64=image_base64,
            collection=collection,
            limit=limit,
            file_id=file_id,
            node_type=node_type,
            block_type=block_type,
            min_importance=min_importance,
            enhanced=enhanced,
            min_score=min_score,
        )

        # REST 返回的是相对路径（前端可能挂在任意 origin 后面），
        # 命令行里要补成绝对 URL 才能直接打开。
        for item in response.get("results", []):
            item["image_uris"] = [
                api.absolute(uri) for uri in item.get("image_uris") or []
            ]

    results = response.get("results", [])
    if enhanced:
        click.echo(f"\n找到 {len(results)} 条结果（检索增强，min_score={min_score}）:\n")
    else:
        click.echo(f"\n找到 {len(results)} 条结果:\n")

    if not results:
        click.echo(
            "无匹配结果：可调低 --min-score 或去掉 --enhanced"
            if enhanced
            else "无匹配结果"
        )
        return

    for index, item in enumerate(results, 1):
        if verbose:
            click.echo("=" * 80)
            if enhanced:
                click.echo(
                    f"[{index}] 重排分: {item.get('score'):.4f}"
                    f"（原始相似度 {item.get('raw_score'):.4f}）"
                )
            else:
                click.echo(f"[{index}] Score: {item.get('score'):.4f}")
            click.echo("-" * 80)
            click.echo(f"Node ID:    {item.get('node_id')}")
            click.echo(f"File ID:    {item.get('file_id')}")
            click.echo(f"类型:       {item.get('node_type')} / {item.get('block_type')}")
            click.echo(f"位置:       {item.get('breadcrumb') or '(根)'}")
            if enhanced:
                click.echo(f"相关性:     {item.get('relevance_reason')}")
                click.echo(f"相邻块:     {item.get('context_count')} 个")
            else:
                click.echo(f"块:         {item.get('block_index')} / {item.get('total_blocks')}")
            click.echo(f"图片:       {item.get('image_count')} 张")
            click.echo("-" * 80)
            click.echo(item.get("content") or "(无切片内容)")
            click.echo("=" * 80)
        else:
            preview = (item.get("content") or "").replace("\n", " ")[:80]
            score = item.get("score")
            if enhanced:
                click.echo(
                    f"[{index}] 重排分: {score:.4f}"
                    f"（原始 {item.get('raw_score'):.4f}）| "
                    f"{item.get('block_type')} | {item.get('breadcrumb') or '(根)'} | "
                    f"图片 {item.get('image_count')} 张"
                )
                click.echo(f"    {item.get('relevance_reason')}")
            else:
                click.echo(
                    f"[{index}] Score: {score:.4f} | {item.get('node_type')} | "
                    f"{item.get('breadcrumb') or '(根)'} | "
                    f"图片 {item.get('image_count')} 张"
                )
            click.echo(f"    {preview}")
            click.echo()

        for uri in item.get("image_uris") or []:
            click.echo(f"    [图] {uri}")


@cli.command()
@common_options
@click.option("-f", "--file-id", required=True, help="要删除的 file_id")
@click.option("-y", "--yes", is_flag=True, help="跳过确认")
def remove(collection: str, file_id: str, yes: bool) -> None:
    """按 file_id 删除文件：向量节点与文档库原文一起删除。

    文件与原文是**完整绑定**的，没有「只删向量」或「只删节点」的选项——
    那会留下原文在、向量缺一块的不一致状态。
    """
    with open_api() as api:
        if not yes and not click.confirm(
            f"确定要删除文件 {file_id} 及其全部节点与原文吗？"
        ):
            click.echo("已取消")
            return

        result = api.delete_file(file_id=file_id, collection=collection)

    click.echo(
        f"✓ 已删除 {result.get('removed_count', 0)} 个节点"
        + ("及文档原文" if result.get("removed_document") else "（文档库中无该原文）")
    )


@cli.command()
@common_options
def info(collection: str) -> None:
    """查看集合、向量维度与文档存储信息。"""
    with open_api() as api:
        health = api.health()
        body = api.collection_info(collection)

    click.echo(f"服务地址:     {api.base_url}")
    click.echo(f"集合名称:     {body.get('collection')}")
    click.echo(f"向量维度:     {body.get('vector_size')}")
    click.echo(f"嵌入后端:     {health.get('backend')}")
    click.echo(f"Qdrant:       {health.get('qdrant')}")
    click.echo(f"文档存储:     {health.get('doc_store')}")
    click.echo(f"节点数量:     {body.get('node_count')}")
    click.echo(f"文档数量:     {body.get('document_count')}")


@cli.command()
@common_options
@click.option("-y", "--yes", is_flag=True, help="跳过确认")
def clear(collection: str, yes: bool) -> None:
    """删除整个集合：向量、集合配置与**该集合全部文件的原文**。

    原文是按 file_id 精确清理的（不是清空整个文档库），所以不会波及其他集合。
    """
    with open_api() as api:
        body = api.collection_info(collection)
        click.echo(
            f"集合 '{collection}' 中有 {body.get('node_count')} 个节点"
        )
        click.echo(
            f"文档库共 {body.get('document_count')} 篇原文"
            "（全局计数：doc_store 不按集合分区，只有本集合的会被删除）"
        )
        click.echo("注意: 同名集合连同其全部原文都会被删除，不可恢复")

        if not yes and not click.confirm(f"确定要删除集合 '{collection}' 吗？"):
            click.echo("已取消")
            return

        result = api.delete_collection(collection)

    click.echo(
        f"✓ 已删除集合 '{collection}'"
        f"（{result.get('removed_nodes', 0)} 个节点、"
        f"{result.get('removed_documents', 0)} 篇原文）"
    )


@cli.command("get-image")
@click.argument("node_id")
@common_options
@click.option("-o", "--out", type=click.Path(), required=True, help="输出图片路径")
@click.option("--index", default=0, help="图片索引，从 0 开始")
def get_image(node_id: str, collection: str, out: str, index: int) -> None:
    """导出检索结果里的图片（图片由 REST 从文档库切片解析）。

    NODE_ID: 从 query 结果中获取
    """
    with open_api() as api:
        data, media_type = api.image_bytes(
            node_id=node_id, image_index=index, collection=collection
        )

    Path(out).write_bytes(data)
    click.echo(f"✓ 已导出第 {index} 张图片 → {out}（{media_type}，{len(data)} 字节）")


@cli.command("list-docs")
@common_options
def list_docs(collection: str) -> None:
    """列出集合中的文件（含各自的节点数）。"""
    with open_api() as api:
        files = api.list_files(collection=collection)

    click.echo(f"服务地址: {api.base_url}")
    click.echo(f"集合:     {collection}")
    click.echo(f"文件数量: {len(files)}\n")

    for item in files:
        click.echo(
            f"  {item.get('file_id')}  {item.get('file_name') or '(未命名)'}  "
            f"{item.get('file_type')}  {item.get('node_count')} 节点  "
            f"{item.get('content_length')} 字符  {item.get('create_time')}"
        )


if __name__ == "__main__":
    cli()
