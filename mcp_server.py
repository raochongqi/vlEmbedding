r"""MCP Server 入口脚本

运行方式:
    .\.venv\Scripts\python.exe mcp_server.py
    .\.venv\Scripts\python.exe mcp_server.py --mode stdio

注意：本进程是 REST 服务（web/backend，默认 :8001）的 HTTP 客户端，
自身不加载模型、不打开 Qdrant。所以**必须先起 REST**：

    .\.venv\Scripts\python.exe -m web.backend.main

MCP 客户端（Open WebUI / LM Studio / Claude Desktop 等）配置:
    streamable-http  ->  http://127.0.0.1:8101/mcp
    stdio            ->  uv run <repo>/mcp_server.py --mode stdio

服务地址由 EMBEDDING_API_URL 指定（默认 http://127.0.0.1:8001）。
"""

import argparse

from src.mcp_server import mcp

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="MCP Server 入口脚本")
    parser.add_argument(
        "--mode",
        type=str,
        default="streamable-http",
        help="运行模式：stdio 或 streamable-http",
    )
    args = parser.parse_args()
    mcp.run(args.mode)
