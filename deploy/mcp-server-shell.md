# 把我们的 MCP 套壳到 dataManager 的 `mcp-server`（粘贴素材）

> 结论先说：**加 2 行代码 + 1 个配置项**，Open WebUI 侧**一个字都不用改**（还是它原有的
> `http://mcp-server:8102/api/v1/mcp` 那条连接），nginx 也**不用改**。之后 AI 对话里就多出
> `kb_query` / `kb_get_collection_info` 两个只读工具。

前情：为什么不给 nginx 加 location？因为 `/api/v1/` 已经指向 fastapi-core、路径原样透传
（`nginx/default.conf.template` 的 `proxy_pass http://fastapi-core:8100;` 不带 URI），
而 `/vl-images/` 这类新路径会落到 `location /` → frontend → 404；新开 location 又要
`resolver` + 变量式 `proxy_pass`（写死上游名的坑你们注释里记着）。core 才是你们的
"子服务网关"（batch-render 就是先例），所以走 core 这条既有路子。

**为什么是"挂载"而不是把工具抄进 `src/tables.py`**：我们的工具语义只有一份（task 前缀、
`<|image|>` 展开、返回正文 500 字截断、图片绝对 URL 的拼法），抄一份到你们那边就变成两处真源。
FastMCP 的 `mount(create_proxy(url), namespace=...)` 正好是"把一个远端 MCP 并进自己的工具表"。

## 1. 改三处

### 1.1 `mcp-server/main.py`

```diff
 from fastmcp import FastMCP
+from fastmcp.server import create_proxy
 from starlette.requests import Request
 from starlette.responses import JSONResponse
@@
     server = FastMCP(name=settings.MCP_SERVER_NAME, lifespan=_lifespan)
     TableTools(client).register(server)
+    # 知识库检索（vlEmbedding）：把远端 MCP 挂成命名空间 kb 的子工具集。
+    # 注意 v4 已删除 FastMCP.as_proxy()，等价物是 fastmcp.server.create_proxy
+    # （迁移说明：as_proxy(backend=X) → create_proxy(target=X)）。
+    server.mount(create_proxy(settings.VL_EMBEDDING_MCP_URL), namespace="kb")
     _register_health_route(server)
```

`namespace="kb"` 的作用是给挂载来的工具加前缀（`query` → `kb_query`），避免与你们的工具重名。
本机工具（`list_tables` / `read_table`）**不受影响**。

### 1.2 `mcp-server/src/config.py`

```diff
         CORE_API_TIMEOUT_SECONDS: 单次后端请求超时（秒）。
+        VL_EMBEDDING_MCP_URL: 知识库检索子服务（vlEmbedding 的 MCP 端点）地址。它是被
+            **挂载**的远端 MCP：本服务的 tools/list 里会多出 kb_* 两个只读工具。
+            缺省 ``http://127.0.0.1:8103/mcp``（本机开发）；Docker 里由 compose 注入
+            ``http://vl-embedding-mcp:8103/mcp``。
@@
     CORE_API_TIMEOUT_SECONDS: float = Field(default=30.0, gt=0)
+    VL_EMBEDDING_MCP_URL: str = "http://127.0.0.1:8103/mcp"
```

### 1.3 `docker-compose.yml`（`mcp-server` 服务）

```diff
     environment:
       - CORE_API_URL=http://fastapi-core:8100
       - MCP_PATH=/api/v1/mcp
+      # 知识库检索（vlEmbedding）：被挂载的远端 MCP。子服务不可达时本服务照常启动，
+      # kb_* 只是暂时不出现；子服务上线后自动出现、不需要重启本容器（已实测）。
+      - VL_EMBEDDING_MCP_URL=http://vl-embedding-mcp:8103/mcp
```

**不要**给 `mcp-server` 加 `depends_on: vl-embedding-mcp`。理由与你们现有立场一致（辅助能力不该
拖住平台入口），而且实测过：**父服务在后端不可达时照常启动并响应 `/health`**，子服务上线后
`kb_*` 自动出现。加了 `depends_on` 反而会把"我们的容器没起来"变成"你们的 MCP 工具服务器也没起来"。

**不要**动 Open WebUI 的 `TOOL_SERVER_CONNECTIONS`。如果你之前已经按本目录早先的说明加过
一条 `vl-embedding-mcp` 的连接，**要把它删掉**（否则同一批工具会出现两遍、还有重名前缀问题）；
注意 OWUI 的 env 是"首启播种"，改 env 重启不生效，得走管理界面或清卷重建（见 `README.md` §4）。

## 2. 实测证据

`tools/mcp_shell_probe/`（本仓库，跑一次约 2 分钟，12 条断言全过）就是用**你们钉的
`fastmcp-slim==4.0.11`** 起一个同构的父服务，然后挂载我们真实的 MCP 服务：

| 断言 | 结果 |
| --- | --- |
| 父服务（fastmcp 4.0.11）能起、能响应 `/health` | PASS |
| **后端不可达时父服务照常启动**（符合你们"启动期不探测后端"） | PASS |
| 子 MCP 离线时 `tools/list` 只剩 `['list_tables']`，你们自己的工具不受影响 | PASS |
| 子 MCP 补起后**不重启父服务**，`kb_*` 自动出现 | PASS |
| 跨实现互操作：父是 Prefect fastmcp 4.0.11，我们是**官方 `mcp` SDK 的 FastMCP**（`stateless_http`） | PASS |
| 客户端只看到**一份** `tools/list`（1 个本机 + N 个挂载），挂载来的全部带 `kb_` 前缀 | PASS |
| 调用真的穿透到 REST（`kb_query` / `kb_get_collection_info` 都取回真实数据） | PASS |
| 结果里的**绝对图片 URL 原样穿过代理** | PASS |

实测的 `tools/list`（工具描述是我们的原文，没有第二份）：

```
- list_tables            本机工具（未被加命名空间）
- kb_query               向量相似度查询：支持文本与图片多模态查询。
- kb_get_collection_info 获取集合信息（只读）
```

## 3. 已知取舍与例外

* **一个权限单位**。OWUI 的授权挂在"连接"上（`config.access_grants` 是连接条目的字段，
  `has_connection_access` 按连接判）。合并后"能用数据表的设备 = 能用知识库"。
  OWUI 的 per-tool 开关只在**单次对话里**由用户自己关，不是管理员层面的分权。
  要恢复分开授权：删掉那行 `mount` 即可回到"两条独立连接"的形态（见 §4 回退）。
* **命名**。挂载来的工具叫 `kb_query` / `kb_get_collection_info`。OWUI 对外的完整名字由它自己
  决定（你们 README 说会被命名空间化成 `data-manager_kb_query`；我读 v0.11.4 的
  `utils/tools.py` 时只确认了 OpenAPI 那条路径是**重名时才**补 `{server_id}_` 前缀，MCP 走的是
  另一条路径，未逐行确认）。无论哪种，`kb_` 都是稳定的分隔符。
* **我们的 MCP 面现在是纯只读的**（2 个工具）：`delete_file` 已从 AI 面撤下（你们的 MCP 面
  明确"只有读工具"，破坏性工具不该从挂载通道混进去），实现保留、一行即可恢复；
  `add_file` 更早就停了。删除仍走 `DELETE /api/admin/files/{file_id}` 与 web 界面。
* **依赖**。`create_proxy` 走的是 client 侧；你们的 `[server]` extra 已经把 `mcp`、`httpx2`、
  `starlette`、`authlib` 都装进来了（我从 `fastmcp_slim-4.0.11.dist-info/METADATA` 核过），
  `[client]` 相对 `[server]` 只多 `py-key-value-aio[filetree,keyring,memory]` 那几个子 extra。
  **但这是静态核对**：我没有在你们的环境里真跑过（你们 `mcp-server/.venv` 当前是坏的 ——
  `uv trampoline failed to spawn Python child process`，基础解释器被移走了，要先 `uv sync`/`uv python install`）。
  首次实测若报缺包，把 extra 改成 `fastmcp-slim[client,server]==4.0.11` 即可。

## 4. 回退

删掉 `main.py` 里那一行 `server.mount(...)`（`create_proxy` 的 import 可留可删），
立刻回到"两个独立 MCP 连接"的形态：工具清单、权限粒度、OWUI 里的两张卡片都回来。
