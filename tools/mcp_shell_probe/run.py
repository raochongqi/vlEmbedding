"""实测：把我们的 MCP 挂到「别人家的 FastMCP 父服务」后面，客户端看到几组工具。

跑法（用本仓库的 torch-free 验证环境，它带官方 mcp 客户端）::

    .\\.venv-gemma\\Scripts\\python.exe tools/mcp_shell_probe/run.py

它做两件事：

1. **分组**：父服务（钉版 fastmcp-slim 4.0.11）挂载 create_proxy(我们的 MCP)，命名空间 `kb`。
   用官方 mcp 客户端拉一次 tools/list，看客户端眼里是「一组工具」还是「多组」。
2. **后端不可达**：先让子 MCP 不在线，看父服务能不能起来、kb_* 会不会出现；
   再补起子 MCP，看**不重启父服务**能否自动恢复。

父服务进程用 ``uv run --no-project --with "fastmcp-slim[server]==4.0.11"`` 起，
不碰 dataManager 仓库，也不碰本仓库的 pyproject。
"""

from __future__ import annotations

import asyncio
import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
PY = REPO / ".venv-gemma" / "Scripts" / "python.exe"
FASTMCP_PIN = "fastmcp-slim[server]==4.0.11"

PROCS: list[subprocess.Popen[str]] = []
FAILURES: list[str] = []
CHECKS = 0


def check(ok: bool, label: str) -> bool:
    """记录一条断言。"""
    global CHECKS
    CHECKS += 1
    print(f"  [{'PASS' if ok else 'FAIL'}] {label}")
    if not ok:
        FAILURES.append(label)
    return ok


def free_port() -> int:
    """要一个空闲端口。"""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def spawn(cmd: list[str], cwd: Path, env: dict[str, str] | None = None) -> subprocess.Popen[str]:
    """起一个子进程（stdout/stderr 合并，便于失败时打印）。"""
    merged = dict(os.environ)
    merged.update(env or {})
    merged.setdefault("PYTHONUTF8", "1")
    proc = subprocess.Popen(
        cmd, cwd=str(cwd), env=merged,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
        errors="replace",
    )
    PROCS.append(proc)
    return proc


def wait_tcp(port: int, timeout: float = 60.0) -> bool:
    """等端口可连。"""
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=1):
                return True
        except OSError:
            time.sleep(0.3)
    return False


def wait_http(url: str, timeout: float = 240.0) -> bool:
    """等一个 HTTP 端点返回 200（父服务的 /health 是自定义路由，能证明 ASGI 真的起来了）。"""
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=2) as resp:
                if resp.status == 200:
                    return True
        except Exception:  # noqa: BLE001 — 起服务期间什么都可能抛
            time.sleep(0.4)
    return False


async def mcp_tools(url: str) -> list[tuple[str, str]]:
    """拉一次 tools/list，返回 [(名字, 描述首行)]。"""
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client

    async with streamable_http_client(url) as (read, write, _):
        async with ClientSession(read, write) as session:
            await session.initialize()
            result = await session.list_tools()
            return [(t.name, (t.description or "").splitlines()[0][:60]) for t in result.tools]


async def mcp_call(url: str, name: str, arguments: dict[str, Any]) -> str:
    """调一个工具，返回文本结果（失败则返回错误文本）。"""
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client

    async with streamable_http_client(url) as (read, write, _):
        async with ClientSession(read, write) as session:
            await session.initialize()
            try:
                result = await session.call_tool(name, arguments)
            except Exception as exc:  # noqa: BLE001
                return f"<调用抛错> {type(exc).__name__}: {exc}"
            parts = []
            for block in result.content or []:
                text = getattr(block, "text", None)
                if text:
                    parts.append(text)
            return "\n".join(parts) or f"<无文本内容，isError={result.isError}>"


def dump(proc: subprocess.Popen[str], label: str) -> None:
    """把一个进程的输出掏出来打印（进程若还活着会阻塞，故只在收尾时用）。"""
    if proc.poll() is None:
        print(f"  ({label} 仍在运行，略过输出)")
        return
    out = proc.stdout.read() if proc.stdout else ""
    print(f"  --- {label} 输出（exit={proc.returncode}）---")
    for line in (out or "").splitlines()[-25:]:
        print(f"    {line}")


def cleanup() -> None:
    """收尾：按进程树杀掉全部子进程（uv 会再派生 python）。"""
    for proc in PROCS:
        if proc.poll() is None:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                           capture_output=True, check=False)


async def scenario_one(child_up: bool) -> None:
    """场景 1：一整套链路都在线。"""
    print("\n[场景 1] 子 MCP 在线：父服务挂载 create_proxy(我们的 MCP, namespace='kb')")
    rest_port, mcp_port, parent_port = free_port(), free_port(), free_port()
    parent = None

    if child_up:
        spawn([str(PY), str(HERE / "fake_rest.py"), str(rest_port)], cwd=HERE)
        spawn([str(PY), str(REPO / "mcp_server.py"), "--mode", "streamable-http"], cwd=REPO, env={
            "EMBEDDING_API_URL": f"http://127.0.0.1:{rest_port}",
            "EMBEDDING_PUBLIC_URL": "http://kb.example.local/api/v1/vl-images",
            "EMBEDDING_MCP_HOST": "127.0.0.1",
            "EMBEDDING_MCP_PORT": str(mcp_port),
        })
        wait_tcp(rest_port)
        check(wait_tcp(mcp_port, 40), "我们的 MCP 在端口上起来了")

    child_url = f"http://127.0.0.1:{mcp_port}/mcp"
    parent = spawn(["uv", "run", "--no-project", "--python", "3.12", "--with", FASTMCP_PIN,
                    "python", "parent.py", child_url, str(parent_port)], cwd=HERE)
    ok = wait_http(f"http://127.0.0.1:{parent_port}/health")
    check(ok, "父服务（fastmcp 4.0.11）起来了并能响应 /health")

    if ok:
        parent_url = f"http://127.0.0.1:{parent_port}/api/v1/mcp"
        tools = await mcp_tools(parent_url)
        print("  tools/list 实际内容：")
        for name, desc in tools:
            print(f"    - {name}  |  {desc}")
        names = {n for n, _ in tools}
        mounted = {n for n in names if n != "list_tables"}
        check("list_tables" in names, "本机工具 list_tables 未被加命名空间")
        check(all(n.startswith("kb_") for n in mounted), "挂载来的工具全部带 kb_ 前缀（命名空间生效）")
        check(len(names) == 1 + len(mounted) and len(mounted) >= 2,
              f"客户端只看到**一份** tools/list：1 个本机 + {len(mounted)} 个挂载，共 {len(names)} 个")

        text = await mcp_call(parent_url, "kb_query", {"text": "链路验证"})
        print(f"  kb_query 返回：{text[:300]}")
        check("11111111-1111-1111-1111-111111111111" in text, "kb_query 真的取到了 REST 的结果")
        check("http://kb.example.local/api/v1/vl-images/api/user/nodes/" in text,
              "绝对 image_url 原样穿过代理（纯文本 URL 通道可用）")

        info = await mcp_call(parent_url, "kb_get_collection_info", {"collection": "default"})
        print(f"  kb_get_collection_info 返回：{info[:200]}")
        check("default" in info, "第二个挂载工具也能调通")
    else:
        assert parent is not None
        dump(parent, "parent")
        check(False, "父服务起不来——见上面输出")


async def scenario_two() -> None:
    """场景 2：子 MCP 先不在线，父服务该不该起来、能不能自愈。"""
    print("\n[场景 2] 子 MCP **先不在线**：父服务能否启动，之后补起子 MCP 能否不重启父服务自愈")
    mcp_port, parent_port = free_port(), free_port()
    child_url = f"http://127.0.0.1:{mcp_port}/mcp"

    parent = spawn(["uv", "run", "--no-project", "--python", "3.12", "--with", FASTMCP_PIN,
                    "python", "parent.py", child_url, str(parent_port)], cwd=HERE)
    up = wait_http(f"http://127.0.0.1:{parent_port}/health", 120)
    check(up, "后端不可达时，父服务仍能启动并响应 /health（符合他们「启动期不探测后端」）")

    if not up:
        dump(parent, "parent")
        return

    parent_url = f"http://127.0.0.1:{parent_port}/api/v1/mcp"
    try:
        tools = await mcp_tools(parent_url)
        names = {n for n, _ in tools}
        print(f"  子服务离线时 tools/list = {sorted(names)}")
        check("list_tables" in names, "父服务自己的工具照常可用（没被拖垮）")
    except Exception as exc:  # noqa: BLE001
        check(False, f"子服务离线时连 tools/list 都拿不到：{type(exc).__name__}: {exc}")

    # 补起子 MCP（假 REST + 我们的 MCP），不动父服务
    rest_port = free_port()
    spawn([str(PY), str(HERE / "fake_rest.py"), str(rest_port)], cwd=HERE)
    spawn([str(PY), str(REPO / "mcp_server.py"), "--mode", "streamable-http"], cwd=REPO, env={
        "EMBEDDING_API_URL": f"http://127.0.0.1:{rest_port}",
        "EMBEDDING_PUBLIC_URL": "http://kb.example.local/api/v1/vl-images",
        "EMBEDDING_MCP_HOST": "127.0.0.1",
        "EMBEDDING_MCP_PORT": str(mcp_port),
    })
    wait_tcp(rest_port)
    check(wait_tcp(mcp_port, 40), "后起的子 MCP 上线了")

    recovered = False
    for _ in range(10):
        try:
            tools = await mcp_tools(parent_url)
            if any(n.startswith("kb_") for n, _ in tools):
                recovered = True
                print(f"  子服务上线后 tools/list = {sorted(n for n, _ in tools)}")
                break
        except Exception:  # noqa: BLE001
            pass
        await asyncio.sleep(2)
    check(recovered, "**不重启父服务**，kb_* 自动出现（代理是动态的、能自愈）")


async def main() -> int:
    """跑两个场景并汇总。"""
    print(f"repo={REPO}\npython={PY}\npin={FASTMCP_PIN}")
    try:
        await scenario_one(child_up=True)
        await scenario_two()
    finally:
        cleanup()
    print(f"\n===== 断言 {CHECKS} 条，失败 {len(FAILURES)} 条 =====")
    for item in FAILURES:
        print(f"  FAIL: {item}")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
