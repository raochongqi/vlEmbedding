"""最小的假 REST —— 只实现「父服务 → 子 MCP → REST」链路上用到的端点。

用途：把我们的 MCP 服务挂到别人家的 FastMCP 父服务后面时，验证工具分组与转发。
不碰真实 ./data，也不加载模型。用法：``python fake_rest.py <port>``。
"""

from __future__ import annotations

import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

NODE_ID = "11111111-1111-1111-1111-111111111111"


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *args: Any) -> None:  # noqa: ANN002, D102 — 静音访问日志
        return

    def _send(self, obj: Any, code: int = 200) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802 — BaseHTTPRequestHandler 规定的名字
        if self.path.startswith("/api/user/collections/"):
            self._send(
                {
                    "collection": "default",
                    "node_count": 1,
                    "document_count": 1,
                    "vector_size": 768,
                    "qdrant_url": "fake",
                }
            )
        elif self.path.startswith("/health"):
            self._send({"status": "ok"})
        else:
            self._send({"detail": f"not found: {self.path}"}, 404)

    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length") or 0)
        self.rfile.read(length)
        if self.path.startswith("/api/user/query"):
            self._send(
                {
                    "success": True,
                    "total": 1,
                    "enhanced": False,
                    "results": [
                        {
                            "score": 0.91,
                            "content": "假检索结果：用于验证父服务→子 MCP→REST 这条链路。",
                            "node_id": NODE_ID,
                            "file_id": "f1",
                            "file_name": "a.md",
                            "node_type": "text",
                            "block_type": "paragraph",
                            "breadcrumb": "a.md > 章节",
                            "block_index": 0,
                            "total_blocks": 1,
                            "importance_score": 0.5,
                            "image_count": 1,
                            "generate_time": "2026-01-01T00:00:00",
                            "image_uris": [
                                f"/api/user/nodes/{NODE_ID}/images/0?collection=default"
                            ],
                        }
                    ],
                }
            )
        else:
            self._send({"detail": f"not found: {self.path}"}, 404)


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), _Handler).serve_forever()
