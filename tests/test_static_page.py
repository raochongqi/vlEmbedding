"""前端静态托管（``mount_frontend``）的测试。

守住三件事：

* 产物目录存在时，``/`` 返回 ``index.html``、静态资源可取、未知路径 404；
* 产物目录不存在时返回 ``False``，且不挂载（开发期只跑 API 是正常状态）；
* **先注册的 API 路由优先于挂载**——这是「页面占 ``/``、``/api/**`` 仍归路由」的唯一保证。

不需要模型与存储：这里刻意用一个空 FastAPI 应用，不触碰 ``web.backend.main`` 的 lifespan。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from fastapi import FastAPI
from fastapi.testclient import TestClient

from web.backend.main import FRONTEND_DIST, app as real_app, mount_frontend

INDEX_HTML = "<!doctype html><title>page</title><div id=root>page-index</div>"


def _dist(tmp_path: Path) -> Path:
    """造一个最小的构建产物目录（index.html + 一个带特征串的资源）。"""
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text(INDEX_HTML, encoding="utf-8")
    (dist / "assets" / "app.js").write_text("console.log('bundle')", encoding="utf-8")
    return dist


def test_root_serves_index(tmp_path: Path) -> None:
    """``/`` 返回页面本身（而不是 JSON）。"""
    app = FastAPI()
    assert mount_frontend(app, _dist(tmp_path)) is True

    with TestClient(app) as client:
        response = client.get("/")

    assert response.status_code == 200
    assert "page-index" in response.text
    assert response.headers["content-type"].startswith("text/html")


def test_asset_and_unknown_path(tmp_path: Path) -> None:
    """静态资源可取；未知路径 404（单页应用没有客户端路由）。"""
    app = FastAPI()
    mount_frontend(app, _dist(tmp_path))

    with TestClient(app) as client:
        asset = client.get("/assets/app.js")
        missing = client.get("/no-such-page")

    assert asset.status_code == 200
    assert "bundle" in asset.text
    assert missing.status_code == 404


def test_api_routes_win_over_mount(tmp_path: Path) -> None:
    """先注册的路由优先：挂载到 ``/`` 不会吃掉 ``/api/**``。"""
    app = FastAPI()

    @app.get("/api/ping")
    async def ping() -> dict[str, str]:
        return {"pong": "ok"}

    mount_frontend(app, _dist(tmp_path))

    with TestClient(app) as client:
        assert client.get("/api/ping").json() == {"pong": "ok"}
        assert "page-index" in client.get("/").text


def test_missing_dist_is_not_mounted(tmp_path: Path) -> None:
    """产物不存在时不挂载：返回 False，``/`` 保持 404。"""
    app = FastAPI()
    assert mount_frontend(app, tmp_path / "nope") is False

    with TestClient(app) as client:
        assert client.get("/").status_code == 404

def test_real_app_mounts_page_when_dist_exists() -> None:
    """``web/backend/main.py`` 末尾那次调用真的接上了（接线测试）。

    ``mount_frontend`` 自己测对了，不等于主应用调了它——漏掉那行调用时四个函数测试
    全绿、页面却是 404。这里直接看主应用的路由表。

    产物目录不存在（没跑过 ``npm run build`` 的环境）时跳过：那不说明接线错了。
    """
    if not FRONTEND_DIST.is_dir():
        pytest.skip(f"{FRONTEND_DIST} 不存在（先 npm run build）")

    static_mounts = [route for route in real_app.routes if getattr(route, "name", "") == "static"]
    assert static_mounts, "主应用没有挂载前端产物"
