"""前端静态托管（``mount_frontend``）的测试。

守住三件事：

* 产物目录存在时，``/`` 返回 ``index.html``、静态资源可取、未知路径 404；
* 产物目录不存在时返回 ``False``，且不挂载（开发期只跑 API 是正常状态）；
* **先注册的 API 路由优先于挂载**——这是「页面占 ``/``、``/api/**`` 仍归路由」的唯一保证。

不需要模型与存储：这里刻意用一个空 FastAPI 应用，不触碰 ``web.backend.main`` 的 lifespan。
"""

from __future__ import annotations

from pathlib import Path


from fastapi import FastAPI
from fastapi.testclient import TestClient

from web.backend.main import mount_frontend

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

def test_create_app_mounts_page(tmp_path: Path) -> None:
    """``create_app(dist_dir)`` 真的把产物挂上去了（接线测试，不依赖真实构建产物）。

    之前那版断言「真实 app 里有 static 挂载」，产物不存在时只能 skip——而 dist 不进 git，
    所以主干/CI 的常态就是 skip。现在把目录作为参数传进来，这条在任何环境都必须执行。
    """
    from web.backend.main import create_app

    app = create_app(_dist(tmp_path))

    # 不进入 lifespan：这里只验路由与静态托管，不需要模型与存储
    client = TestClient(app)
    assert "page-index" in client.get("/").text
    assert client.get("/meta").json()["name"] == "Embedding Web UI"


def test_create_app_without_dist_serves_no_page(tmp_path: Path) -> None:
    """产物不存在时 ``/`` 是 404，但 ``/meta`` 照常（应用级路由与产物无关）。"""
    from web.backend.main import create_app

    client = TestClient(create_app(tmp_path / "nope"))
    assert client.get("/").status_code == 404
    assert client.get("/meta").status_code == 200


def test_router_order_meta_before_mount(tmp_path: Path) -> None:
    """``/meta`` 注册在挂载之前：页面占 ``/`` 不会把应用级路由一起吃掉。"""
    from web.backend.main import create_app

    client = TestClient(create_app(_dist(tmp_path)))
    assert client.get("/meta").json() == {
        "name": "Embedding Web UI",
        "version": "0.1.0",
        "docs": "/docs",
    }
    assert "page-index" in client.get("/").text
