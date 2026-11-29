r"""dataManager 编排的端到端验收：**图片出口**（fastapi-core 转接）+ **MCP 套壳**。

它验证的是"移植进 dataManager 之后"这条链路，而不是本项目单独跑的样子：

    浏览器 / AI 对话 ──▶ fastapi-core(/api/v1/vl-images/...) ──▶ vl-embedding-api
    AI 对话 ──▶ mcp-server(/api/v1/mcp) ──挂载──▶ vl-embedding-mcp ──▶ vl-embedding-api

前置（三个都得起着；怎么起见 vl-embedding/README.md 的「在 dataManager 里」一节）：

    vl-embedding-api   容器，发布到 ``--api``（默认 http://127.0.0.1:18001）
    fastapi-core       宿主或容器，``--core``（默认 http://127.0.0.1:18100）
    mcp-server         宿主或容器，``--mcp``（默认 http://127.0.0.1:18102）

跑法（用本仓库的 torch-free 环境，它带官方 mcp 客户端）::

    .\.venv-gemma\Scripts\python.exe tools/datamanager_relay_check.py

断言（每行一个）：

    [1] 入库一篇内嵌图片的文档（经 REST，SSE）
    [2] 检索拿到带图的节点（node_id + image_count）
    [3] 上游直连可取图（先隔离"上游好使"与"转接好使"）
    [4] **经 fastapi-core 取图**：200 + PNG magic + image/* content-type
    [5] 同一个前缀下的**破坏性端点不可达**：DELETE → 404，且集合仍然在
    [6] 非 UUID 的 node_id → 422（"能力 URL"的形状是钉死的）
    [7] 从 mcp-server 拉 tools/list：出现 kb_query / kb_get_collection_info（套壳生效）
    [7b] 调 kb_query：它给出的 image_uris 是**对外地址**，且那个 URL 真能取回 PNG（人点得开）
    [8] 收尾：删掉测试集合
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import io
import json
import sys
import time
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.api_client import ApiClient, ApiError  # noqa: E402  （先补 sys.path 才能 import）

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"

FAILURES: list[str] = []
CHECKS = 0


def check(ok: bool, label: str) -> bool:
    """记录一条断言（ASCII 标记，避免 Windows GBK 控制台报错）。"""
    global CHECKS
    CHECKS += 1
    print(f"  [{'PASS' if ok else 'FAIL'}] {label}")
    if not ok:
        FAILURES.append(label)
    return ok


def build_fixture() -> bytes:
    """生成一篇带内嵌图片的 Markdown（图片是检索时会被切出来的那张）。"""
    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (64, 48), (30, 120, 200)).save(buffer, format="PNG")
    data_uri = base64.b64encode(buffer.getvalue()).decode()
    return (
        "# 图片转接验收文档\n\n"
        "## 概述\n\n项目代号 **Relay-42**，用于验证经 fastapi-core 的取图链路。\n\n"
        f"## 架构图\n\n![架构示意图](data:image/png;base64,{data_uri})\n\n"
        "## 结论\n\nRelay-42 的指标向好。\n"
    ).encode("utf-8")


async def mcp_tools(url: str) -> list[str]:
    """从 MCP 端点拉一次 tools/list，返回工具名。"""
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client

    async with streamable_http_client(url) as (read, write, _):
        async with ClientSession(read, write) as session:
            await session.initialize()
            result = await session.list_tools()
            return [tool.name for tool in result.tools]


async def mcp_call(url: str, name: str, arguments: dict[str, object]) -> str:
    """调一个 MCP 工具，返回文本结果。"""
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client

    async with streamable_http_client(url) as (read, write, _):
        async with ClientSession(read, write) as session:
            await session.initialize()
            result = await session.call_tool(name, arguments)
            parts = [getattr(block, "text", "") for block in result.content or []]
            return "\n".join(part for part in parts if part)


def wait_for_nodes(
    api: ApiClient, collection: str, timeout_s: float = 1800.0, interval: float = 15.0
) -> dict[str, object] | None:
    """等集合里出现向量节点（QEMU 下图片编码是分钟级，上传请求会先超时）。

    Args:
        api: REST 客户端。
        collection: 集合名。
        timeout_s: 最长等待秒数。
        interval: 轮询间隔秒数。

    Returns:
        dict | None: 就绪时的集合信息；超时则返回最后一次拿到的（可能是 None）。
    """
    deadline = time.time() + timeout_s
    last: dict[str, object] | None = None
    while time.time() < deadline:
        if collection in api.list_collections():
            last = api.collection_info(collection)
            if int(last.get("node_count", 0) or 0) > 0:
                return last
        time.sleep(interval)
    return last


def main() -> int:
    parser = argparse.ArgumentParser(description="dataManager 编排端到端验收")
    parser.add_argument("--api", default="http://127.0.0.1:18001", help="vl-embedding-api 基址")
    parser.add_argument("--core", default="http://127.0.0.1:18100", help="fastapi-core 基址")
    parser.add_argument("--mcp", default="http://127.0.0.1:18102", help="mcp-server 基址")
    parser.add_argument(
        "--public-base",
        default="http://127.0.0.1:18100/api/v1/vl-images",
        help="vl-embedding-mcp 的 EMBEDDING_PUBLIC_URL（图片 URL 的前缀）",
    )
    parser.add_argument("--collection", default="relay_e2e", help="测试用集合名")
    args = parser.parse_args()

    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass

    collection = args.collection
    # 超时给足：QEMU 模拟 arm64 时，一次带图入库是分钟级（图片编码是瓶颈）
    api = ApiClient(base_url=args.api, timeout=httpx.Timeout(1800.0))

    print(f"\n[1] 入库（REST {args.api}，集合 {collection}）")
    existing = api.collection_info(collection) if collection in api.list_collections() else None
    if existing and int(existing.get("node_count", 0) or 0) > 0:
        check(True, f"集合已有 {existing['node_count']} 个节点，复用（跳过重复入库）")
        file_id = "(reused)"
    else:
        try:
            done = api.upload_file(
                file_name="relay_e2e.md", content=build_fixture(), collection=collection
            )
            file_id = str(done.get("file_id", ""))
            check(bool(file_id), f"入库完成（file_id={file_id}，{done.get('node_count')} 个节点）")
        except ApiError as error:
            print(f"      上传请求未等到应答（{error}）—— 服务端仍在处理，改为轮询等待")
            info = wait_for_nodes(api, collection)
            nodes = info.get("node_count") if info else None
            check(
                bool(info) and int(info.get("node_count", 0) or 0) > 0,
                f"等待后节点已就绪（node_count={nodes}）",
            )
            file_id = "(waited)"

    print("\n[2] 检索带图节点")
    payload = api.query(text="架构图", collection=collection, limit=5)
    hits = [item for item in payload.get("results", []) if item.get("image_count")]
    if not check(bool(hits), f"检索到带图节点（{len(payload.get('results', []))} 条结果）"):
        api.delete_collection(collection)
        return 1
    node_id = str(hits[0]["node_id"])
    print(f"      node_id={node_id}  image_count={hits[0]['image_count']}")

    print("\n[3] 上游直连取图（先隔离「上游好使」与「转接好使」）")
    upstream = f"{args.api}/api/user/nodes/{node_id}/images/0"
    direct = httpx.get(upstream, params={"collection": collection}, timeout=60)
    check(direct.status_code == 200, f"上游直接可取（{direct.status_code}）")
    check(direct.content[:8] == PNG_MAGIC, "上游回的是 PNG 字节流")

    print("\n[4] 经 fastapi-core 取图（图片出口）")
    relayed_url = f"{args.core}/api/v1/vl-images/api/user/nodes/{node_id}/images/0"
    relayed = httpx.get(relayed_url, params={"collection": collection}, timeout=60)
    check(relayed.status_code == 200, f"经 core 可取（{relayed.status_code}）")
    check(relayed.content[:8] == PNG_MAGIC, "经 core 回的是同一张 PNG")
    check(
        relayed.headers.get("content-type", "").startswith("image/"),
        f"media_type 原样透传（{relayed.headers.get('content-type')}）",
    )
    check(relayed.content == direct.content, "与上游直连的字节完全一致")

    print("\n[5] 破坏性端点必须够不着（同一个前缀下）")
    destructive = httpx.delete(
        f"{args.core}/api/v1/vl-images/api/admin/collections/{collection}", timeout=60
    )
    check(destructive.status_code == 404, f"DELETE 集合 → {destructive.status_code}（期望 404）")
    check(collection in api.list_collections(), "集合仍然存在（没被删掉）")

    print("\n[6] 形状校验：非 UUID 的 node_id")
    bad = httpx.get(f"{args.core}/api/v1/vl-images/api/user/nodes/not-a-uuid/images/0", timeout=60)
    check(bad.status_code == 422, f"非 UUID → {bad.status_code}（期望 422，且没打到下游）")

    print("\n[7] MCP 套壳：从 mcp-server 拉工具清单")
    mcp_url = f"{args.mcp}/api/v1/mcp"
    try:
        names = asyncio.run(mcp_tools(mcp_url))
        print(f"      tools/list = {names}")
        check("kb_query" in names, "出现 kb_query（知识库检索经套壳暴露）")
        check("kb_get_collection_info" in names, "出现 kb_get_collection_info")
        check("list_tables" in names, "mcp-server 自己的工具仍在")
    except Exception as error:  # noqa: BLE001 - 端点不可达时给一条可读的失败
        check(False, f"tools/list 取不到：{type(error).__name__}: {error}")

    print("\n[7b] AI 对话里那句图片 URL：能不能真取回图")
    try:
        raw = asyncio.run(
            mcp_call(mcp_url, "kb_query", {"text": "架构图", "collection": collection})
        )
        payload = json.loads(raw)
        uris = [uri for item in payload.get("results", []) for uri in item.get("image_uris", [])]
        print(f"      image_uris = {uris[:2]}")
        if check(bool(uris), "kb_query 结果里带 image_uris"):
            uri = str(uris[0])
            check(
                uri.startswith(args.public_base),
                f"URL 指向对外地址（前缀 {args.public_base}）",
            )
            fetched = httpx.get(uri, timeout=60)
            check(fetched.status_code == 200, f"那个 URL 真的可取（{fetched.status_code}）")
            check(fetched.content[:8] == PNG_MAGIC, "取回的是 PNG（人点得开）")
    except Exception as error:  # noqa: BLE001
        check(False, f"kb_query 失败：{type(error).__name__}: {error}")

    print("\n[8] 收尾")
    api.delete_collection(collection)
    check(collection not in api.list_collections(), f"测试集合已清理（剩余 {api.list_collections()}）")
    api.close()

    print("\n" + "=" * 70)
    if FAILURES:
        print(f"失败：{len(FAILURES)}/{CHECKS} 项断言未通过")
        for item in FAILURES:
            print(f"  - {item}")
        print("=" * 70)
        return 1
    print(f"全部 {CHECKS} 项断言通过 ✓")
    print("=" * 70)
    return 0


if __name__ == "__main__":
    sys.exit(main())
