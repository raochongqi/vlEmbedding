# 编排到 dataManager（参考片段，勿直接改 dataManager 仓库）

本目录只是**给 dataManager 用的粘贴素材**：镜像本身由仓库根的 `Dockerfile` 构建，
这里不含任何需要进镜像的东西（`.dockerignore` 已经把 `deploy/` 排除）。

> 现状：按 2026-10-13 的决定，**暂不合并进 dataManager**，先把容器做出来并验证。
> 2026-10-14 追加：MCP 侧改成**套壳**（挂到 dataManager 自己的 `mcp-server` 后面，见
> `mcp-server-shell.md`）—— 不再单独占一条 OWUI 连接；图片出口仍未定（§5）。
> 同日修正：`EMBEDDING_PUBLIC_URL` 早先被我挂在了 api 容器上，**它在那边没有任何读者**，
> 已在 compose 片段里挪到 mcp（细节见 §5）。

## 1. 两个服务

| 服务 | 镜像目标 | 端口（仅 Docker 网络内） | 职责 |
| --- | --- | --- | --- |
| `vl-embedding-api` | `--target api` | 8001 | 存储的唯一所有者：REST + Qdrant + doc_store + 嵌入模型 |
| `vl-embedding-mcp` | `--target mcp` | **8103** | MCP 端点：纯 HTTP 代理，不加载模型、不碰存储 |

> `vl-embedding-mcp` 的消费方是 dataManager 自己的 `mcp-server`（**被它挂载**，见 §4），
> 不是 OWUI 直连 —— 所以它也不需要出现在 nginx 或 OWUI 的任何配置里。

端口选择理由：`8101` 是 OnlyOffice 的宿主端口、`8102` 已被 dataManager 自己的
`mcp-server` 占用；两个服务都**不发布**到宿主机，与平台"子服务不对外暴露"的原则一致。

## 2. compose 片段

见 `docker-compose.fragment.yml`。要点：

* `vl-embedding-api` 用 **`depends_on` + `service_healthy`** 门禁：MCP 是纯代理，
  上游没好之前起来只会返回错误。
* `vl-embedding-mcp` **不进 nginx 的 depends_on**：它只是辅助能力，
  起不来不该拖住平台入口（与你们对 `mcp-server` 的处理一致）。
* 数据卷 `vl_embedding_data` 同时装 Qdrant 的本地文件与 SQLite 原文库
  —— 备份要跟 `backup-mongo` 分开做，和 `openwebui_data` 同理。
* `platform: linux/arm64` 与你们其它服务保持一致（本机 amd64 调试时注释掉）。

## 3. .env 追加项

```dotenv
# ──── 向量检索服务（vlEmbedding）────
# 生命周期与端口都由 compose 写死，这里通常不需要动。
# 仅当要覆盖内置模型时：把宿主目录挂进 api 容器并改这个路径
VL_EMBEDDING_MODEL_PATH=/model
```

## 4. 接到 Open WebUI：**不要再加第二条连接**（改成"套壳"）

我们的 MCP 被 dataManager 自己的 `mcp-server` **挂载**进去 —— 见 `mcp-server-shell.md`。
他们那边加一行即可：

```python
server.mount(create_proxy("http://vl-embedding-mcp:8103/mcp"), namespace="kb")
```

之后 OWUI 原有的那条 `http://mcp-server:8102/api/v1/mcp` 连接里就会多出
`kb_query` / `kb_get_collection_info` 两个只读工具。**OWUI 与 nginx 都不用改。**

为什么这么接（而不是给 OWUI 再挂一条连接）：

* **一条连接 = 一个权限单位**。OWUI 的 `config.access_grants` 挂在连接条目上：两条连接可以分别
  授权，一条不能。这是套壳唯一的代价（已确认接受）。
* OWUI 本来就把它拿到的 MCP 工具**摊平**成一维命名空间（只在重名时才用 `{server_id}_` 兜底，
  见 issue #18233），所以两条连接换不来"更好的分组"，只会多一张卡片、多一份要维护的授权。
* 工具语义只有一份（task 前缀、图片 URL 拼法、返回正文 500 字截断），不复制到他们仓库。

⚠️ 如果你**已经**按本目录早先的说明给 OWUI 加过 `vl-embedding-mcp` 那条连接，**要删掉它**，
否则同一批工具会出现两遍。删的时候当心 OWUI 的两个坑（都来自你们 README）：

1. OWUI 的 env 是"**首启播种**"（`ENABLE_PERSISTENT_CONFIG` 默认开）。改了
   `TOOL_SERVER_CONNECTIONS` 后重启容器**不会**生效 —— 要么从管理员入口在界面上手工删，
   要么清 `openwebui_data` 卷重建；**别**关持久化开关。
2. 条目必须带 `"path": ""`，漏了会让 `GET /api/v1/configs/tool_servers` 500、管理页打不开。

早先那条连接条目长这样（留在这儿是为了让你一眼认出要删的是哪条）：

```json
{"url":"http://vl-embedding-mcp:8103/mcp","path":"","type":"mcp","auth_type":"none","forward_cookies":false,"headers":{},"key":"","config":{"enable":true,"access_grants":[{"principal_type":"user","principal_id":"*","permission":"read"}]},"info":{"id":"vl-embedding","name":"知识库检索","description":"多模态文档检索：query / get_collection_info"}}
```

## 5. 图片 URL：出口**仍未定**（与 MCP 套壳无关）

`query` 返回的 `image_uris` 是绝对 HTTP URL，而容器里现在只能是内网地址
（`http://vl-embedding-api:8001/api/user/nodes/<id>/images/0?collection=...`），浏览器打不开。

这条通道**必须**是纯文本 URL —— 图片不可能跟着 MCP 走：MCP 的图片内容块在各客户端上行为不一致
（OWUI 会在发给模型前把 tool image 剥掉；ChatGPT Desktop 会把 base64 当文本灌进上下文）。
所以"图片出口"是独立的一件事，选它不影响 MCP 怎么接。

两个候选（推荐第一个）：

| 方案 | 改哪里 | 代价 |
| --- | --- | --- |
| **core 两跳转发**（推荐） | fastapi-core 加一个**结构化转发**路由，挂在 `/api/v1/` 下 → 于是 **nginx 零改动**（`location /api/v1/` 已经指向 core，路径原样透传） | 图片字节多过一遍 Python 进程；core 多一个下游依赖 |
| nginx 直接放通 | nginx 模板加一个只放通取图路径的 location | 多一个对外网关面；要 `resolver` + **变量式** `proxy_pass`（写死上游名会让入口在 OWUI 没起来时 `[emerg]` 起不来 —— 你们注释里记着这个坑） |

⚠️ **core 那边千万别写路径透传**。如果图省事写成 `/{path:path}` 拼给上游，那么
`http://IP/api/v1/vl-images/api/admin/collections/<name>` 就成了**局域网可达的破坏性端点**（DELETE 会真删集合）。
上游路径必须由**模板常量**拼出（`node_id` / `image_index` 由 FastAPI 的类型先挡掉），安全才是按构造成立的。

配套，两种方案都要改：`EMBEDDING_PUBLIC_URL` 设在 **vl-embedding-mcp** 容器上
（**不是 api** —— api 只返回相对路径，它那边的同名变量没有任何读者），值为对应方案的前缀。
CSP 与 CORS 都不用动：AI 入口（8123/8124）的 server 块没有 `add_header CSP`；平台口(80) 的
`img-src 'self'` 覆盖同源的 `/api/v1/...`。唯一会撞的是 core 的 `CORS_ORIGINS=http://localhost`
（只影响从 AI 入口 origin 发起的 `fetch()`，`<img>` 和点链接不受影响）。

留个备选记录：nginx 放通的完整写法（若最终选它）：

```nginx
# 只放通图片，不放通检索：URL 里的 node_id 是 UUID，属"能力 URL"式防护
location ~ ^/vl-images/api/user/nodes/[0-9a-f-]+/images/[0-9]+$ {
    resolver 127.0.0.11 valid=10s;
    set $vl_api http://vl-embedding-api:8001;
    rewrite ^/vl-images/(.*)$ /$1 break;
    proxy_pass $vl_api;
}
```

同时把 **vl-embedding-mcp** 容器的 `EMBEDDING_PUBLIC_URL` 设为 `http://${SERVER_IP}/vl-images`
（`docker-compose.fragment.yml` 里已把这项从 api 挪到 mcp，并留了两种方案的注释）。

## 6. 验收清单

以下命令都在**容器网络内**跑（`docker exec -it data-manager-nginx sh`，或从宿主机用容器 IP）：

```bash
# 1) 两个容器都健康
docker inspect --format '{{.State.Health.Status}}' data-manager-vl-embedding-api
docker inspect --format '{{.State.Health.Status}}' data-manager-vl-embedding-mcp

# 2) 入库一篇文档（经 REST，SSE）
curl -N -F "file=@测试.md" -F "collection=default" http://vl-embedding-api:8001/api/admin/files

# 3) 我们的 MCP 自身：应只有 query / get_collection_info 两个工具
curl -s -X POST http://vl-embedding-mcp:8103/mcp \
  -H 'Accept: application/json, text/event-stream' -H 'Content-Type: application/json' \
  -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"cli","version":"1"}}}'

# 4) 套壳是否生效：从 dataManager 的 mcp-server 看工具清单，
#    应出现 kb_query / kb_get_collection_info（与 list_tables / read_table 同一份 tools/list）
curl -s -X POST http://mcp-server:8102/api/v1/mcp \
  -H 'Accept: application/json, text/event-stream' -H 'Content-Type: application/json' \
  -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"cli","version":"1"}}}'
```

分工：第 3 步验"我们这边没坏"，第 4 步验"套壳真的接上了"。真实链路（端到端 35 项断言）用
仓库根的 `test_mcp_server.py`；套壳机制本身用 `tools/mcp_shell_probe/`。

## 7. 老 ARM 上的运行前自检

部署目标是**低于 ARMv8.2-A** 的 arm64。onnxruntime 在这个 CPU 级别上出过
Illegal instruction 的历史问题（见 `tools/arm64_probe/README.md` 里的上游 issue）。
在本机 QEMU 下已实测通过，但真机第一次部署时建议先跑一次：

```bash
docker run --rm --entrypoint python vl-embedding-api:latest -c "
import onnxruntime, numpy as np, os
print('ort', onnxruntime.__version__)
s = onnxruntime.InferenceSession('/model/onnx/model_quantized.onnx',
                                 providers=['CPUExecutionProvider'])
import numpy as np
out = s.run(None, {
    'input_ids': np.ones((1, 8), dtype=np.int64),
    'attention_mask': np.ones((1, 8), dtype=np.int64),
    'image_features': np.zeros((0, 512), dtype=np.float32),
    'video_features': np.zeros((0, 512), dtype=np.float32),
    'audio_features': np.zeros((0, 512), dtype=np.float32),
})
print('sentence_embedding', out[1].shape, 'finite', np.isfinite(out[1]).all())
"
```

打印出 `sentence_embedding (1, 768) finite True` 就说明这个 CPU 能跑；
若进程以 `Illegal instruction` 退出，则需按 `tools/arm64_probe/README.md`
里的备选方案处理（钉 onnxruntime 版本 / 回落到 llama.cpp GGUF）。
