"""模仿 dataManager 的 mcp-server：本机工具 + 挂载一个远端 MCP 代理。

必须跑在钉版 ``fastmcp-slim[server]==4.0.11``（与 dataManager/mcp-server 一致）下：

    uv run --no-project --python 3.12 --with "fastmcp-slim[server]==4.0.11" \\
        python parent.py <child_mcp_url> <port> [--no-mount]

注意 v4 已删除 ``FastMCP.as_proxy()``，改用 ``fastmcp.server.create_proxy``。
"""

from __future__ import annotations

import sys

import uvicorn
from fastmcp import FastMCP
from fastmcp.server import create_proxy
from starlette.requests import Request
from starlette.responses import JSONResponse


def build(child_url: str | None) -> FastMCP:
    """装配父服务：一个本机工具（未命名空间）+ 可选的一个挂载代理（命名空间 kb）。"""
    server = FastMCP(name="data-manager")

    @server.tool
    def list_tables() -> str:
        """本机假工具：证明未命名空间的工具与挂载来的工具共存在同一份 tools/list 里。"""
        return "fake-catalog"

    if child_url:
        server.mount(create_proxy(child_url), namespace="kb")

    @server.custom_route("/health", methods=["GET"])
    async def _health(_request: Request) -> JSONResponse:
        return JSONResponse({"status": "ok", "service": "data-manager"})

    return server


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    child = None if "--no-mount" in sys.argv else args[0]
    port = int(args[-1])
    print(f"[parent] port={port} child={child}", flush=True)
    uvicorn.run(build(child).http_app(path="/api/v1/mcp"), host="127.0.0.1", port=port,
                log_level="warning")
