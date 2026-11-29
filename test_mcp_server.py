r"""MCP Server 端到端测试

对**真实运行中**的 MCP 服务器发起 streamable-http 调用，覆盖全部 2 个工具，
并断言资源与危险工具（含已撤出的 delete_file）确实已下线（失败时以非零退出码结束）。

前提：MCP 是 REST 的纯代理（见 spec §17），所以 **REST 必须在线**。
本脚本可以直接把 REST 拉起来（``--spawn-rest``，用临时存储，不影响 ./data），
MCP 服务本身仍需单独启动——它本来就是独立进程，这样才验证了
「REST 与 MCP 分属两个进程、各自不会再抢本地 Qdrant 独占锁」这个核心改动。

使用方式::

    # 终端 1：REST（存储的唯一所有者）
    .\.venv\Scripts\python.exe -m web.backend.main

    # 终端 2：MCP（纯 HTTP 代理）
    .\.venv\Scripts\python.exe mcp_server.py

    # 终端 3：跑测试（加 --spawn-rest 则无需终端 1）
    .\.venv\Scripts\python.exe test_mcp_server.py --spawn-rest

可通过 ``--url`` 指定 MCP 地址，``--api-url`` 指定 REST 地址，
``--collection`` 指定集合名（默认 ``mcp_e2e``，测试结束会清理该集合
与它写入的原文，不触碰其他集合）。
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import io
import json
import sys
import tempfile
import threading
import time
from pathlib import Path

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from PIL import Image as PILImage

from src.api_client import ApiClient, ApiError

#: 现在是 2 个只读工具。delete_file 已撤出 AI 面（本服务要挂到 dataManager 的只读
#: mcp-server 后面，破坏性工具不该从挂载通道混进去）；add_file 已停用（写入可靠性未验证）、
#: clear_collection 已移除（一次抹掉整库太危险）、get_node_image 已移除（图片改走 HTTP URL）。
EXPECTED_TOOLS = {"query", "get_collection_info"}

#: 明确断言**不**存在的工具（防止将来被顺手加回来）
FORBIDDEN_TOOLS = {
    "delete_file",
    "add_file",
    "clear_collection",
    "get_node_image",
    "remove_by_node_ids",
    "remove_by_file_id",
}

FAILURES: list[str] = []
CHECKS = 0


def check(condition: bool, label: str) -> bool:
    """记录并打印一条断言结果（ASCII 标记，避免 Windows GBK 控制台报错）。"""
    global CHECKS
    CHECKS += 1
    if condition:
        print(f"  [PASS] {label}")
    else:
        print(f"  [FAIL] {label}")
        FAILURES.append(label)
    return condition


def build_fixture_file(directory: Path) -> Path:
    """生成一个包含标题、表格和内嵌图片的 Markdown 测试文件。"""
    buffer = io.BytesIO()
    # 用纯色块而非随机噪声，避免压缩后体积波动
    PILImage.new("RGB", (64, 48), (30, 120, 200)).save(buffer, format="PNG")
    data_uri = base64.b64encode(buffer.getvalue()).decode()

    content = f"""# MCP 端到端测试文档

## 概述

本文档用于验证 MCP 服务器的查询、取图与删除链路是否可用。
项目代号为 **Zephyr-77**，部署区域为华东三区。

## 指标表格

| 季度 | 营收（万元） | 同比 |
| --- | --- | --- |
| Q1 | 1280 | +12% |
| Q2 | 1475 | +15% |

## 架构图

![架构示意图](data:image/png;base64,{data_uri})

## 结论

Zephyr-77 项目的核心指标持续向好，华东三区贡献最高。
"""
    path = directory / "mcp_e2e_fixture.md"
    path.write_text(content, encoding="utf-8")
    return path


def build_query_image(directory: Path) -> Path:
    """生成一张用于「以图搜图」的查询图片。"""
    path = directory / "query.png"
    PILImage.new("RGB", (64, 48), (30, 120, 200)).save(path, format="PNG")
    return path


# --------------------------------------------------------------- 可选：拉起 REST
def start_rest(api_url: str, directory: Path) -> tuple[object, threading.Thread]:
    """在当前进程内用 uvicorn 起一个 REST 服务（临时存储）。

    必须在 import ``web.backend.config`` **之前**设置好环境变量——
    ``Settings`` 是模块级单例，导入时就把环境读完了。
    """
    import os

    os.environ["EMBEDDING_QDRANT_PATH"] = str(directory / "qdrant")
    os.environ["EMBEDDING_DOC_STORE_PATH"] = str(directory / "doc_store.db")
    os.environ["EMBEDDING_API_URL"] = api_url
    os.environ["EMBEDDING_PUBLIC_URL"] = api_url

    import uvicorn

    from web.backend.main import app

    port = int(api_url.rsplit(":", 1)[1])
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)

    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    deadline = time.time() + 60
    while time.time() < deadline:
        try:
            if httpx.get(f"{api_url}/health", timeout=2).status_code == 200:
                return server, thread
        except httpx.HTTPError:
            time.sleep(0.3)

    raise RuntimeError(f"REST 服务未能在 60 秒内就绪: {api_url}")


def ingest_via_rest(api: ApiClient, file_path: Path, collection: str) -> dict:
    """经 REST 入库——MCP 侧已停用 add_file，所以数据必须从 REST 侧灌入。"""
    return api.upload_file(
        file_name=file_path.name,
        content=file_path.read_bytes(),
        collection=collection,
    )


async def run_tests(
    server_url: str, api_url: str, collection: str, expect_api_url: str
) -> None:
    print("=" * 70)
    print(f"MCP 端到端测试  ->  {server_url}")
    print(f"REST 后端       ->  {api_url}")
    print(f"集合            ->  {collection}")
    print("=" * 70)

    api = ApiClient(base_url=api_url, public_url=api_url)

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        fixture = build_fixture_file(tmp_path)
        query_image = build_query_image(tmp_path)

        # 起点干净（重复跑不会相互干扰）
        try:
            api.delete_collection(collection)
        except Exception:  # noqa: BLE001 - 集合不存在时正常
            pass

        async with streamable_http_client(server_url) as (read, write, _):
            async with ClientSession(read, write) as session:
                await session.initialize()

                # ---------- 工具与资源清单 ----------
                print("\n[1] 工具/资源清单")
                tools = {t.name for t in (await session.list_tools()).tools}
                missing = EXPECTED_TOOLS - tools
                check(not missing, f"3 个工具齐备（缺失: {sorted(missing) or '无'}）")

                unexpected = tools - EXPECTED_TOOLS
                check(not unexpected, f"没有多余工具（多余: {sorted(unexpected) or '无'}）")

                leaked = tools & FORBIDDEN_TOOLS
                check(
                    not leaked,
                    f"危险/未验证的工具未暴露（泄露: {sorted(leaked) or '无'}）",
                )

                templates = await session.list_resource_templates()
                check(
                    not templates.resourceTemplates,
                    "图片资源模板已全部移除（图片改走 HTTP URL）",
                )

                # ---------- 不存在的集合必须报错，而不是被顺手创建 ----------
                print("\n[2] get_collection_info（集合不存在）")
                missing = await session.call_tool(
                    "get_collection_info", {"collection": collection}
                )
                check(missing.isError is True, "读接口对不存在的集合返回 MCP 错误")
                check(
                    collection not in api.list_collections(),
                    f"读接口没有顺手创建幽灵集合（集合: {api.list_collections()}）",
                )

                # ---------- 经 REST 入库，MCP 侧应立刻看得到 ----------
                print("\n[3] REST 入库 -> MCP 可见")
                done = ingest_via_rest(api, fixture, collection)
                node_count = int(done.get("node_count", 0))
                file_id = done.get("file_id")
                check(node_count >= 3, f"入库节点数 >= 3（实际 {node_count}）")

                info = json.loads(
                    (await session.call_tool(
                        "get_collection_info", {"collection": collection}
                    )).content[0].text
                )
                check(
                    info.get("node_count") == node_count,
                    f"MCP 看到的节点数与 REST 一致（{info.get('node_count')} vs {node_count}）",
                )
                check(
                    info.get("api_url") == expect_api_url,
                    f"报告了 REST 地址（{info.get('api_url')}，期望 {expect_api_url}）",
                )
                check(info.get("document_count") is not None, "报告了文档库文档数")
                doc_count_start = info.get("document_count", 0)

                # ---------- query（普通） ----------
                print("\n[4] query（普通向量检索）")
                q = json.loads(
                    (await session.call_tool(
                        "query",
                        {"text": "Zephyr-77 项目部署在哪个区域", "collection": collection, "limit": 5},
                    )).content[0].text
                )
                results = q.get("results", [])
                check(len(results) > 0, f"返回结果（{len(results)} 条）")
                check(q.get("total") == len(results), "total 与结果数一致")
                if results:
                    top = results[0]
                    check(
                        "华东三区" in top.get("content", "")
                        or "Zephyr-77" in top.get("content", ""),
                        f"Top-1 命中相关内容（score={top.get('score')}）",
                    )
                    check(
                        all(
                            k in top
                            for k in (
                                "node_id",
                                "file_id",
                                "block_type",
                                "breadcrumb",
                                "image_uris",
                            )
                        ),
                        "结果字段完整",
                    )

                # ---------- query（enhanced） ----------
                print("\n[5] query（enhanced 检索增强）")
                qe = json.loads(
                    (await session.call_tool(
                        "query",
                        {
                            "text": "Q2 营收是多少",
                            "collection": collection,
                            "limit": 3,
                            "enhanced": True,
                            "min_score": 0.0,
                        },
                    )).content[0].text
                )
                check(qe.get("enhanced") is True, "返回 enhanced=true 标记")
                check(len(qe.get("results", [])) > 0, "增强检索有结果")
                if qe.get("results"):
                    first = qe["results"][0]
                    check(
                        "raw_score" in first
                        and "relevance_reason" in first
                        and "context_count" in first,
                        "增强字段齐全（raw_score/relevance_reason/context_count）",
                    )
                    check(
                        first.get("score", 0) >= first.get("raw_score", 0) - 1e-6,
                        f"重排分 >= 原始分（{first.get('score')} >= {first.get('raw_score')}）",
                    )

                # ---------- query（图片查询） ----------
                #
                # 用 image_base64 而不是 image_path：容器化部署时 MCP 服务在另一个
                # 文件系统里，客户端机上的路径它读不到（image_path 只在 MCP 与本
                # 测试同机时有意义）。同时验证"路径不存在"会给出可操作的中文提示。
                print("\n[6] query（以图搜图）")
                qi = json.loads(
                    (await session.call_tool(
                        "query",
                        {
                            "text": "",
                            "image_base64": base64.b64encode(
                                query_image.read_bytes()
                            ).decode(),
                            "collection": collection,
                            "limit": 3,
                        },
                    )).content[0].text
                )
                check(len(qi.get("results", [])) > 0, f"图片查询返回结果（{len(qi.get('results', []))} 条）")

                missing_image = json.loads(
                    (await session.call_tool(
                        "query",
                        {
                            "text": "",
                            "image_path": "/nonexistent/definitely-not-here.png",
                            "collection": collection,
                            "limit": 3,
                        },
                    )).content[0].text
                )
                check(
                    "读取查询图片失败" in missing_image.get("error", ""),
                    "image_path 不存在时给出可操作提示（并指向 image_base64）",
                )

                # ---------- 图片通道：绝对 URL 且真的能取到 PNG ----------
                print("\n[7] 图片通道（HTTP URL 而非图片内容块）")
                img_q = json.loads(
                    (await session.call_tool(
                        "query",
                        {"text": "架构示意图", "collection": collection, "limit": 10},
                    )).content[0].text
                )
                with_image = [r for r in img_q.get("results", []) if r.get("image_count", 0) > 0]
                check(bool(with_image), f"找到含图片的节点（{len(with_image)} 个）")

                if with_image:
                    item = with_image[0]
                    uris = item.get("image_uris") or []
                    check(bool(uris), f"结果带 image_uris（{[u.rsplit('/', 1)[-1] for u in uris]}）")
                    if uris:
                        check(
                            all(u.startswith("http://") or u.startswith("https://") for u in uris),
                            "image_uris 是绝对 URL（人可点开）",
                        )
                        response = httpx.get(uris[0], timeout=30)
                        check(response.status_code == 200, f"URL 可直接取到图片（{response.status_code}）")
                        check(
                            response.content[:8] == b"\x89PNG\r\n\x1a\n",
                            "取回的是合法 PNG 字节流",
                        )
                        check(
                            response.headers.get("content-type", "").startswith("image/"),
                            f"media_type 正确（{response.headers.get('content-type')}）",
                        )

                # ---------- 删除：MCP 侧已不提供，改由 REST 做（并验证完整绑定） ----------
                # delete_file 已从 AI 面撤下（套壳到 dataManager 的只读 MCP 面），
                # 所以这里不可能再经 MCP 调它；删除路径本身仍由 REST 拥有。
                print("\n[8] 删除（REST：向量 + 原文一起删）")
                removed = api.delete_file(file_id=file_id, collection=collection)
                check(removed.get("success") is True, f"删除成功（{removed.get('message')}）")
                check(
                    removed.get("removed_count") == node_count,
                    f"删除节点数与入库数一致（{removed.get('removed_count')} vs {node_count}）",
                )
                check(
                    removed.get("removed_document") is True,
                    "同时删掉了文档库原文（完整绑定）",
                )

                info = json.loads(
                    (await session.call_tool(
                        "get_collection_info", {"collection": collection}
                    )).content[0].text
                )
                check(info.get("node_count") == 0, f"集合已空（实际 {info.get('node_count')}）")
                check(
                    info.get("document_count") == doc_count_start - 1,
                    f"文档库回到基线（{doc_count_start} -> {info.get('document_count')}）",
                )

                # ---------- 删不存在的文件应报 404 ----------
                print("\n[9] 删除不存在的 file_id（REST 404，且不经 MCP）")
                try:
                    api.delete_file(file_id=file_id, collection=collection)
                    check(False, "不存在的文件应当报错")
                except ApiError as error:
                    check(error.status_code == 404, f"返回 404（实际 {error.status_code}）")

                # ---------- 多集合共存 ----------
                print("\n[10] 多集合共存")
                second = f"{collection}_2"
                done2 = ingest_via_rest(api, fixture, second)
                info_b = json.loads(
                    (await session.call_tool(
                        "get_collection_info", {"collection": second}
                    )).content[0].text
                )
                check(
                    info_b.get("node_count") == int(done2.get("node_count", 0)),
                    f"第二个集合独立可见（{info_b.get('node_count')}）",
                )

                # 删掉第二集合：它的原文也应一并消失
                api.delete_collection(second)
                final = json.loads(
                    (await session.call_tool(
                        "get_collection_info", {"collection": collection}
                    )).content[0].text
                )
                check(
                    final.get("document_count") == doc_count_start - 1,
                    f"删除集合会连它的原文一起清掉"
                    f"（{doc_count_start} -> {final.get('document_count')}）",
                )

        # ---------- 收尾：不留残留集合 ----------
        print("\n[11] 收尾")
        for name in (collection, f"{collection}_2"):
            try:
                api.delete_collection(name)
            except Exception:  # noqa: BLE001 - 已经不存在就跳过
                pass
        check(
            collection not in api.list_collections(),
            f"测试集合已清理（剩余: {api.list_collections()}）",
        )

    api.close()

    print("\n" + "=" * 70)
    if FAILURES:
        print(f"测试失败：{len(FAILURES)}/{CHECKS} 项断言未通过")
        for failure in FAILURES:
            print(f"  - {failure}")
        print("=" * 70)
        sys.exit(1)
    print(f"全部 {CHECKS} 项断言通过 ✓")
    print("=" * 70)


def main() -> None:
    # Windows 控制台默认 GBK，直接 print 中文/符号会 UnicodeEncodeError
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass

    parser = argparse.ArgumentParser(description="MCP Server 端到端测试")
    parser.add_argument("--url", default="http://127.0.0.1:8101/mcp", help="MCP 服务地址")
    parser.add_argument("--api-url", default="http://127.0.0.1:8001", help="REST 服务地址")
    parser.add_argument("--collection", default="mcp_e2e", help="测试用集合名")
    parser.add_argument(
        "--expect-api-url",
        default=None,
        help=(
            "期望 MCP 端报告的 REST 地址。容器场景下它与 --api-url 不同："
            "MCP 报告的是容器网络内的地址（如 http://vl-embedding-api:8001），"
            "而 --api-url 是测试机看到的地址。默认取 --api-url。"
        ),
    )
    parser.add_argument(
        "--spawn-rest",
        action="store_true",
        help="在本进程内拉起 REST（临时存储），省掉一个终端",
    )
    args = parser.parse_args()

    # ignore_cleanup_errors：Windows 下 qdrant 本地模式的 ``.lock`` 在进程退出前一直被持有，
    # 临时目录删不掉。那是收尾噪声，不该把"断言全绿"变成退出码 1。
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as rest_tmp:
        if args.spawn_rest:
            print(f"启动临时 REST 服务: {args.api_url}（存储: {rest_tmp}）")
            start_rest(args.api_url, Path(rest_tmp))
        else:
            try:
                health = httpx.get(f"{args.api_url}/health", timeout=5).json()
                print(f"REST 已在线: {args.api_url}（后端 {health.get('backend')}）")
            except httpx.HTTPError as error:
                print(f"[FAIL] REST 不可达 {args.api_url}: {error}")
                print("  MCP 是 REST 的纯代理，请先启动 REST 或用 --spawn-rest")
                sys.exit(1)

        asyncio.run(
            run_tests(
                args.url,
                args.api_url,
                args.collection,
                args.expect_api_url or args.api_url,
            )
        )


if __name__ == "__main__":
    main()
