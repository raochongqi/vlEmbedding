# vlEmbedding

多模态文档向量化与检索：把 PDF / DOCX / XLSX / Markdown / 图片转成 **Markdown AST**，按语义节点分块并生成
嵌入向量，存入 **Qdrant（向量）+ SQLite（原文）** 双存储，提供 REST / MCP / CLI 三种调用方式。

## 架构

```
文件 ──file_transform──▶ Markdown ──md_ast──▶ AST 树 ──transforms──▶ 叶子节点 ──▶ NodeChunk
                                                                          │
                                          ┌───────────────────────────────┤
                                          ▼                               ▼
                              Qdrant：向量 + 元数据              doc_store：压缩后的原文
                              （不含图片 base64）                （按 char 偏移切片取用）

MCP (:8101) ──HTTP──┐
CLI         ──HTTP──┼──▶ REST (:8001) ──▶ Qdrant + doc_store + Embedder
                    │     存储的唯一所有者
```

**只有 REST 服务进程打开存储**。MCP 与 CLI 都是它的 HTTP 客户端，自己不加载模型、
不碰 Qdrant —— 这样本地模式下「同一存储目录只允许一个 Qdrant client」的独占锁问题
根本不会发生，MCP 进程也因此能在毫秒级启动。

* **文档处理**：`md_ast` 用 markdown-it-py 解析成树，保留标题层级、表格结构与字符偏移；
  `transforms` 负责节点聚合/超长分割、图片压缩、以及相邻节点的重叠片段计算。
* **双存储**：Qdrant payload 只存图片**元数据**，图片 base64 留在 SQLite 里按需切片，
  避免把大段 base64 塞进向量库。
* **嵌入增强**：待嵌入文本会融入标题路径（breadcrumb）、前后文重叠、块类型提示。
* **嵌入后端**：EmbeddingGemma 2（ONNX int8 / 纯 CPU），**不需要 torch**。

| 项目 | 值 |
| --- | --- |
| 模型 | EmbeddingGemma 2（`onnx-community/embeddinggemma-2-ONNX`，int8） |
| 运行时 | onnxruntime + transformers（仅分词器与图像预处理器），纯 CPU |
| 维度 | **512**（原生 768，MRL 可切 768/256/128；128 不推荐，见下） |
| 权重 | 517MB；载入约 2.5s；文本编码 ~50ms、图片编码约 2–5s/张 |

> 历史：本仓库原先同时支持 Qwen3-VL-Embedding-2B（torch + bitsandbytes 4bit + CUDA）。
> 与边缘/容器目标（无 GPU、arm64）冲突，已**整体移除**（代码、依赖、配置项）。

## 安装

```bash
uv sync                              # 装依赖（不含 torch，快且小）
python tools/fetch_model.py --out models/gemmaEmbedding   # 取模型（518MB）
```

`tools/fetch_model.py` 从 `hf-mirror.com` 按白名单拉取推理必需的 8 个文件并校验；
上游仓库里还有 fp32/fp16/q4/audio 等变体（全量 6.1GB），脚本只取 int8 那两个编码器。
模型目录：

```
models/gemmaEmbedding/            # ONNX int8（可用 EMBEDDING_MODEL_PATH 覆盖）
```

`models/gemmaEmbedding` 取自 `onnx-community/embeddinggemma-2-ONNX`，需包含
`onnx/model_quantized.onnx(+.onnx_data)`、`onnx/vision_encoder_quantized.onnx(+.onnx_data)`
以及 `config.json` / `tokenizer.json` / `processor_config.json`。

> **`models/` 不进 git**（`.gitignore` 里明确排除）：0.5GB 会让每次 clone 都拖着它，而它可由
> 上面那条命令复现。它是**部署资产**——换机器/新克隆后先跑一次取模型，再 `docker build`
> （镜像直接从 `models/gemmaEmbedding/` COPY，构建期不需要联网）。
> 校验现有目录是否齐全：`python tools/fetch_model.py --out models/gemmaEmbedding --check-only`。

## 运行配置

`EMBEDDING_BACKEND` 现在只接受 `gemma`（唯一后端）。保留它是为了让写错的值**立刻报错**，
而不是静默使用默认值；将来若再加后端，向量维度与集合的绑定关系也需要这个显式开关。

可选覆盖（均可用环境变量）：

| 变量 | 作用 | 取值 |
| --- | --- | --- |
| `EMBEDDING_MODEL_PATH` | 覆盖模型目录 | 路径 |
| `EMBEDDING_TRUNCATE_DIM` | MRL 截断维度（**默认 512**） | `768`/`512`/`256`/`128` |
| `EMBEDDING_MAX_SOFT_TOKENS` | 每张图的视觉 soft token 预算，**图片编码速度的主要开关** | `70`/`140`/`280`/`560`/`1120` |
| `EMBEDDING_ORT_THREADS` | ONNX Runtime intra-op 线程数（**容器/QEMU 建议设 2**，避免线程池自旋被放大） | 整数 ≥ 1 |
| `EMBEDDING_TOKEN_ESTIMATOR` | 分块计数用哪种分词器（默认 `model` = 模型自带） | `model`/`cl100k` |
| `EMBEDDING_API_URL` | MCP / CLI 连接 REST 的地址（**连接**地址，不能填 `0.0.0.0`） | 默认 `http://127.0.0.1:8001` |
| `EMBEDDING_PUBLIC_URL` | 拼图片绝对 URL 用的**对外**地址（容器化后通常与 API_URL 不同） | 默认取 `EMBEDDING_API_URL` |
| `EMBEDDING_QDRANT_URL` | 走 Qdrant server 模式（只有直接连库的进程需要） | 如 `http://localhost:6333` |

实测参考（数字都由本仓库 `tools/bench_*.py` 跑出，可复现）：

* `EMBEDDING_TRUNCATE_DIM` **默认已设为 512**：官方降幅仅 −0.3%(文本)/−0.5%(图像)/−1.1%(多模态)，
  本仓库两个独立语料实测与 768 维排名完全一致，省 1.5 倍存储。
  256 省 3 倍（官方多模态 −4.7%、实测 −2.1%）；128 **不推荐**
  （官方"128d 仅适合纯文本"，多模态整体掉 −22.6%，而本仓库图片节点与文本共享同一向量空间）。
* `EMBEDDING_MAX_SOFT_TOKENS=70` 相对默认 280，**入库快 1.9x**，合成语料上排名完全一致
  （但该语料未检验"答案只在图像像素里"的场景，真实图表语料需自行标定）。

> ⚠️ **向量维度与集合绑定**：两个后端维度不同，**不能写入同一个集合**。
> 换维度后旧集合打不开，只能把它连同原文一起删掉，再用新维度重新入库：
>
> ```bash
> python cli.py clear -c <集合> -y     # 删集合（向量 + 集合配置 + 该集合原文）
> python cli.py add 文档.pdf -c <集合> # 重新入库，集合按当前维度重建
> ```
>
> 这正是 `DELETE /collections/{name}` 会连集合本身一起删、而不再提供「只清空向量」
> 的原因——只删点的话，集合的维度配置仍留在 `data/qdrant/meta.json` 里，之后照样打不开。
> 维度不匹配时会给出可操作的一行报错，而不是 traceback。

> ⚠️ **后聚合目前是空转的**：`aggregate_tree()` 把 44 个叶子原样返回 44 个，
> 虽然每篇文档总共才 144–297 token。两个原因：markdown 段落被包成只含一个 `TextNode` 的
> `ParagraphNode` 而被 `can_merge` 拒绝；且聚合发生在 `convert_tree` **之前**（此时还没有
> 兄弟 `TextNode`）。修好后的模拟结果是 **44 → 20 个节点（2.2×）**。**已记录未修**。

## CLI

CLI 是 REST 的客户端，**需要 REST 在线**（服务地址取 `EMBEDDING_API_URL`，默认 `http://127.0.0.1:8001`）。

```bash
python cli.py add 文档.pdf -c default -v            # 入库（分块 + 嵌入增强）
python cli.py query "查询文本" -c default -l 5 -v
python cli.py query "查询文本" -c default --enhanced -v   # 检索增强（重排 + 相邻块上下文）
python cli.py query "图片 示意图" --block-type image -v
python cli.py query "" -i 查询图.png -c default      # 纯图片查询
python cli.py get-image <node_id> -o out.png        # 导出检索到的图片
python cli.py list-docs -c default                  # 列出集合中的文件
python cli.py info -c default                       # 集合 / 维度 / 节点数 / 文档数
python cli.py remove -f <file_id> -y                # 删文件：节点与原文一起删
python cli.py clear -c default -y                   # 删集合：向量 + 该集合全部原文
```

常用过滤：`--file-id` / `--node-type`（text/table/image）/ `--block-type`（text/table/image/mixed）/
`--min-importance`。

**删除只有这两条**：文件与原文是**完整绑定**的，没有节点级删除、也没有单独的「清空原文」——
那会留下「原文在、向量缺一块」的不一致状态。删集合时原文按 `file_id` 精确清理，
不会波及别的集合（doc_store 不按集合分区，所以这一步必须精确）。

**检索增强**（`--enhanced`）走两阶段检索：先按向量取候选集，再按块类型权重与重要性分数重排，
并为每条结果附上相邻块上下文（`--min-score` 控制相似度阈值，默认 0.5）。
此时 `--node-type` / `--min-importance` 不生效。MCP 的 `query` 工具同样支持
`enhanced=True` + `min_score`。

## MCP Server

```bash
# 终端 1：存储的唯一所有者
python -m web.backend.main                      # 默认监听 0.0.0.0:8001
# 终端 2：纯 HTTP 代理（不加载模型、不打开 Qdrant，秒起）
python mcp_server.py --mode streamable-http     # 默认监听 0.0.0.0:8101
```

MCP 端点：`http://127.0.0.1:8101/mcp`（streamable-http，无状态）。

工具只有 **2 个，全是只读**：

| 工具 | 说明 |
| --- | --- |
| `query` | 向量检索（文本 / 图片 / 混合，支持 `enhanced`） |
| `get_collection_info` | 集合信息（只读） |

三个**刻意不暴露**的能力（实现都还在，只是没注册）：

* `delete_file` 的注册已注释掉 —— 本服务是挂在 dataManager 的 `mcp-server` 后面的
  （那个面是**只读**的：它的 README 写明"不写数据（只有读工具）"），破坏性工具不该从
  挂载通道混进去。删除请走 `DELETE /api/admin/files/{file_id}` 或 web 界面。
  要恢复就把 `src/mcp_server.py` 里那段 `@mcp.tool(...)` 取消注释。
* `add_file` 的注册已注释掉 —— agent 写入的可靠性还没验证过，入库请走 REST 上传接口或前端。
  要恢复就把 `src/mcp_server.py` 里那段 `@mcp.tool()` 取消注释。
* `clear_collection` 直接删掉了 —— 它一次抹掉整个库，交给 agent 太危险。
  （另一个选择：Open WebUI 的 **Function Name Filter List** 可以把某个工具从模型可见列表里过滤掉。）

**图片不走 MCP**。原 `get_node_image` 工具与两个 `image://` 资源已移除，原因是 MCP 的图片内容块
在各客户端上行为互不一致，且存在把 base64 当文本灌进模型上下文的失败模式：

| 客户端 | 工具返回图片时的实际行为 |
| --- | --- |
| ChatGPT Desktop | 不认 `ImageContent`，把 base64 当文本送给模型 → 满屏 base64、上下文爆掉 |
| Open WebUI | 图片存成文件、UI 里能看到，但发请求前**被剥掉**，模型永远看不到（Chat Completions 与 Responses 两条路径都是） |
| Claude Desktop | 能渲染（折叠在工具面板里），`audience:["user"]` 生效 |
| Claude Code / CLI | 图片被静默丢弃，只剩元数据 |

所以 `query` 返回的 `image_uris` 是**绝对 HTTP URL**：人在界面上点得开，模型只读到一行。
要让模型真正「看到」图，需要额外方案：入库时生成图像描述、客户端插件把图作为用户消息重新注入、
或换一个认 `audience` 注解的客户端。

## REST API

```bash
python -m web.backend.main                      # 默认监听 0.0.0.0:8001
# 或
uv run uvicorn web.backend.main:app --host 0.0.0.0 --port 8001
```

交互文档在 `/docs`，健康检查 `GET /health`（返回后端名与向量维度）。
API 前缀默认 `/api`（`EMBEDDING_API_PREFIX` 可改）。
存储布局：向量库 `./data/qdrant`，原文库 `./data/doc_store.db`
（`EMBEDDING_QDRANT_PATH` / `EMBEDDING_DOC_STORE_PATH` 可覆盖）。
这三个路径是 **REST 服务**的配置，CLI 与 MCP 不再有对应选项。

**用户侧**

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/api/user/query` | 查询。文本 / 文本+`image_base64` / 纯元数据过滤三种模式；`enhanced=true` 走检索增强 |
| GET | `/api/user/nodes/{node_id}` | 节点详情 |
| GET | `/api/user/nodes/{node_id}/images/{index}` | 取图（返回二进制，`media_type` 取自内嵌 data URI） |
| GET | `/api/user/collections/{name}` | 集合信息（节点数/文档数/向量维度） |

**管理侧**

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/api/admin/files` | 上传入库，SSE 流式返回 `processing` → `done`/`error` |
| GET | `/api/admin/files` | 文件列表（含各文件节点数） |
| GET | `/api/admin/files/{file_id}` | 文件详情（含 Markdown 全文） |
| DELETE | `/api/admin/files/{file_id}` | **删文件**：该文件全部向量 + 文档库原文（两者完整绑定；都不存在 → 404） |
| GET | `/api/admin/collections` | 集合列表 |
| DELETE | `/api/admin/collections/{name}` | **删集合**：向量 + 集合配置/磁盘数据 + 该集合全部文件的原文 |

只有这两条删除路由。原版还有 `DELETE /admin/nodes`（按节点删）与
`DELETE /admin/collections/{name}?drop=true`、`DELETE /admin/documents`，都已移除：
节点级删除会留下不一致状态，而 `?drop` 的存在理由是换嵌入维度，当前维度已固定。

**读接口不会创建集合**：`GET /user/collections/{name}`、`GET /user/nodes/...` 与
`POST /user/query` 在集合不存在时返回 **404**（集合名拼错不该长得像"库里没有相关内容"）；
`GET /admin/files` 不 404，只是 `node_count` 一律为 0。
只有写入路径（`POST /admin/files`）会按需建集合。

**并发**：因为只有 REST 进程打开存储，MCP / CLI / 前端可以**同时**访问，
不会再出现 `Storage folder ./data/qdrant is already accessed by another instance`。
若确实需要多个进程各自直连 Qdrant（例如跑 `tools/` 下的基准脚本），
起一个 Qdrant server 并设置：

```bash
$env:EMBEDDING_QDRANT_URL = 'http://localhost:6333'
```

## Docker

**单镜像、双进程** —— 一个 `Dockerfile` 一个镜像，两种跑法只差 `command`：

```bash
docker build -t vl-embedding .        # 1.15GB（含 542MB 模型）
```

| 跑法 | command | 端口（容器内） | 说明 |
| --- | --- | --- | --- |
| `api` | `python -m web.backend.main`（镜像默认 CMD） | 8001 | 存储的唯一所有者；数据在 `/data` 卷 |
| `mcp` | `python mcp_server.py` | 8103 | 纯 HTTP 代理，不加载模型、不打开 Qdrant |

```bash
docker network create vl-net
docker run -d --name vl-api --network vl-net -v vl-data:/data vl-embedding
docker run -d --name vl-mcp --network vl-net \
  -e EMBEDDING_API_URL=http://vl-api:8001 \
  -e EMBEDDING_PUBLIC_URL=http://<对外地址>/api/v1/vl-images \
  vl-embedding python mcp_server.py
```

**为什么不是两个镜像**：模型现在跟着源码树走（见下），而两个镜像的 venv 层本来就是同一批层，
分开只剩"多构建一次、多一个 tag"。**真正防止 MCP 碰存储的是它不挂数据卷**（上面第二条命令
没有 `-v vl-data:/data`），而不是镜像里有没有模型文件。

要点：

* **模型从源码树 COPY**（`models/gemmaEmbedding/` → `/model`，构建期不联网），并在构建期就用
  `tools/fetch_model.py --check-only` 校验齐全性 —— 缺文件是**构建失败**，不是等容器起来才发现。
  `models/` **不进 git**（0.5GB 会让每次 clone 都拖着它），按部署资产放磁盘上，预置/刷新见「安装」。
  代价：每次构建要向守护进程传 518MB 构建上下文。
* **不装 torch**：`Gemma4ImageProcessorPil` 替掉了强制要求 torch 的 `AutoImageProcessor`，
  最终嵌入余弦相似度 0.99999993（文本路径逐比特一致）。镜像因此小一个数量级。
* **端口都不对外发布**，与 dataManager「子服务不暴露」的原则一致。本项目就住在 dataManager 的
  `vl-embedding/` 下，编排见该仓库的 `docker-compose.yml` 与本文下一节。
* **部署目标是低于 ARMv8.2-A 的老 arm64**：已用 QEMU 的 `QEMU_CPU=cortex-a53/a72`
  模拟出没有 dotprod/FP16 的 CPU（并用 `AT_HWCAP` 做控制组证明该变量确实生效），
  在 arm64 容器里跑通**完整 Embedder**（文本向量与图片向量都是 512 维、已归一化、
  无 Illegal instruction）。真机首部署建议再跑一次
  `tools/arm64_probe/acceptance.py`（见 `tools/arm64_probe/README.md`）。

## 在 dataManager 里（本项目的部署形态）

本服务是 dataManager 的一个子服务（`vl-embedding/`）：**单镜像、两个容器**，都在容器网络内、
**不发布端口**。编排写在 dataManager 的 `docker-compose.yml`。

| 服务 | command | 端口 | 说明 |
| --- | --- | --- | --- |
| `vl-embedding-api` | 镜像默认（`python -m web.backend.main`） | 8001 | **唯一**挂 `vl_embedding_data` 卷的进程（独占锁靠这个隔离） |
| `vl-embedding-mcp` | `python mcp_server.py` | 8103 | 纯 HTTP 代理，不挂卷、不加载模型 |

### 构建前置：模型必须已在磁盘上

`models/gemmaEmbedding/` 不进 git（0.5GB），而镜像直接 COPY 它（构建期不联网）：

```bash
cd vl-embedding
python tools/fetch_model.py --out models/gemmaEmbedding    # 518MB，仅首次/换机器
cd .. && docker compose up -d --build vl-embedding-api vl-embedding-mcp
```

构建期会 `--check-only` 校验那 8 个必需文件 —— 缺文件是**构建失败**，不是等容器起来才发现。

### MCP：被 dataManager 的 `mcp-server` **挂载**（不新增 OWUI 连接）

`mcp-server/main.py` 里一行：

```python
server.mount(create_proxy(settings.VL_EMBEDDING_MCP_URL), namespace="kb")
```

于是 OWUI 原有的那条工具服务器连接里就多出 `kb_query` / `kb_get_collection_info`（只读），
**OWUI 与 nginx 都不用改**。三个要点：

* **一条连接 = 一个权限单位**：OWUI 的 `access_grants` 挂在连接条目上，合并之后"能用数据表的
  设备 = 能用知识库"。要恢复分开授权，删掉那行 `mount` 即可（回到两条独立连接）。
* **我们的 MCP 面是纯只读的**（2 个工具）：`delete_file` 的注册被注释掉（实现与单测都保留，
  取消注释即恢复），因为那个 MCP 面明确"只有读工具"。删除走 `DELETE /api/admin/files/{file_id}`
  或本项目的 web 界面。
* 后端不可达时 `mcp-server` **照常启动**、`kb_*` 只是暂时不出现，后端上线后自动回来
  （不需要重启它）。机制与实测（12 条断言）见 `tools/mcp_shell_probe/`。

### 人在哪里入库与检索：平台「知识库」页 + 网关六条路由

AI 侧的读通道是上面那条 MCP 挂载；**人侧的写与验**走平台 SPA 的 `/knowledge` 页
（`frontend/domains/knowledge/`），它经 fastapi-core 的 `/api/v1/knowledge/*` 转接本服务的 REST：

| 平台端点（fastapi-core） | 本服务的端点 | 说明 |
| --- | --- | --- |
| `GET /knowledge/files` | `GET /api/admin/files` | 资料清单（含每份的节点数） |
| `POST /knowledge/files` | `POST /api/admin/files` | 入库：**SSE 逐字节透传**（`processing` → `done`/`error`） |
| `GET /knowledge/files/{id}` | `GET /api/admin/files/{file_id}` | 详情（含 Markdown 全文） |
| `DELETE /knowledge/files/{id}` | `DELETE /api/admin/files/{file_id}` | 删一份资料（向量与原文一起删） |
| `POST /knowledge/query` | `POST /api/user/query` | 检索：文本 / 以图搜图（`image_base64`）/ 只按条件浏览（无词无图 + `file_id` / `block_type`） |
| `GET /knowledge/collection` | `GET /api/user/collections/default` | 库信息；本服务的 404（集合不存在）在页面上就是「空库」 |

三条与本服务有关的约定：

* **集合名由网关填死 `default`**：平台界面里没有「集合」这个概念，故 `default` 是人在平台上操作的唯一集合
  （CLI 与 MCP 仍可指定别的集合）。
* **网关不照抄本服务的准入规则**（`supported_file_types` / `max_upload_size`）：它把 4xx 原样透出，页面上
  显示的就是本服务那句 `detail`。故改这两个配置**只需改这里**；平台侧只有一处镜像的预检
  （`frontend/contracts/knowledge.ts`）需要跟着改，而那是 UX 而不是判据。
* **网关给入库单独放了 1800s 超时**（读接口 30s），故比这更久的入库会由网关报错 ——
  那时本服务其实还在正常跑，之后用 `GET /api/admin/files` 就能看到它。
* **两处检索口径由平台侧决定**（都在网关里写清、不在界面上露旋钮）：**① `enhanced`** 按"有没有词/图"派生
  —— 有则走两阶段（`ContextRetriever`：召回 + 按块类型权重重排 + 相邻块上下文），无则走单阶段过滤扫描
  （本服务对"没有文本也没有图片"的两阶段检索直接 400，故"只按条件浏览"必须走单阶段）；**② `min_score`
  默认 0**（不丢结果），界面上的"只看高相关"才给 0.5。故平台的搜索结果里**弱相关的也会列出来**，
  由人看着相关度判断 —— 阈值不再由网关偷偷替用户决定。

### 图片出口：经 fastapi-core **两跳转发**

图片不能走 MCP 的内容块（各客户端行为不一致，见「已知限制」），只能走纯文本 HTTP URL，
所以它需要一条**浏览器够得着**的路径。做法是在 fastapi-core 加一个**结构化转发**路由：

```
浏览器（AI 对话里的图片链接）
   └─▶ http://<SERVER_IP>/api/v1/vl-images/api/user/nodes/{id}/images/{i}
          └─ nginx 的 /api/v1/（本来就指向 core、路径原样透传）⇒ **nginx 零改动**
             └─ fastapi-core 转发 ⇒ vl-embedding-api:8001/api/user/nodes/{id}/images/{i}
```

* 网关侧代码：`fastapi-core/app/api/v1/vl_embedding.py` +
  `fastapi-core/app/services/vl_embedding/client.py`。
* **刻意不做路径透传**：上游路径由模板常量拼出，`node_id` / `image_index` 先经 FastAPI 类型校验，
  故 `…/vl-images/api/admin/collections/{name}` 这类破坏性端点在**结构上**到不了
  （`fastapi-core/tests/test_vl_embedding_app.py` 用结构性断言钉住这一点）。
* 我们这边的配置：`EMBEDDING_PUBLIC_URL=http://${SERVER_IP}/api/v1/vl-images`，**必须设在
  `vl-embedding-mcp` 容器上** —— 只有 MCP 进程会拼绝对 URL，api 只返回相对路径。

### 验收

```bash
# 1) 两个容器都健康
docker inspect --format '{{.State.Health.Status}}' data-manager-vl-embedding-api
docker inspect --format '{{.State.Health.Status}}' data-manager-vl-embedding-mcp

# 2) 套壳生效：从 mcp-server 看工具清单，应出现 kb_query / kb_get_collection_info
#    （或直接在 OWUI 的「工具 → 扩展功能」里看）

# 3) 取图：浏览器点开 AI 对话里给出的图片链接，或
curl -sI "http://<SERVER_IP>/api/v1/vl-images/api/user/nodes/<node_id>/images/0?collection=default"

# 4) 破坏性端点必须不可达（404 —— 这是"不做透传"的现场证据）
curl -s -o /dev/null -w '%{http_code}\n' -X DELETE \
  "http://<SERVER_IP>/api/v1/vl-images/api/admin/collections/default"
```

## 评测与测试

```bash
uv run python -m pytest tests -q                 # 210+ 项测试（快速，不需要起服务）
# 注意用 `python -m pytest`（不是 `pytest`）：后者不会把 cwd 放进 sys.path，`import src` 会失败

# MCP 端到端：需要 REST 与 MCP 两个进程（--spawn-rest 可自动拉起 REST）
python test_mcp_server.py --spawn-rest          # 35 项断言，含图片 URL 真实可取的验证

python tools/make_eval_corpus.py --out eval_corpus    # 生成含图表的合成语料
python tools/ab_eval.py --docs eval_corpus/docs \
                        --queries eval_corpus/queries.jsonl   # 检索评测（标注查询）
```

## 目录结构

```
cli.py                     命令行入口（REST 客户端）
mcp_server.py              MCP server 入口（REST 代理）
Dockerfile                 单镜像双进程（api / mcp 只差 command）
src/app_context.py         共享上下文：存储的唯一持有者（REST 用）
src/api_client.py          REST 客户端（MCP 与 CLI 共用）
src/config.py              模型目录、维度、图片预算、ORT 线程数
src/file_transform.py      文件 → Markdown
src/md_ast/                Markdown → AST（parser / nodes / transforms）
src/document_processor.py  统一文档处理入口
src/db/doc_store.py        SQLite 压缩文档存储
src/db/types.py            NodeChunk 等类型
src/vector_store_v2.py     Qdrant 向量存储（payload + 切片取原文）
src/retriever.py           检索增强（类型加权 / 上下文扩展 / 按标题检索）
src/embedder.py            嵌入管理器（批量 + 上下文增强 + 查询前缀）
src/embedding_gemma2.py    EmbeddingGemma 2 的 ONNX int8 封装
src/reranker.py            可插拔重排序接口（默认 NoOp，不引入重量级依赖）
web/backend/               REST API（FastAPI：routers / schemas / config / deps）
web/frontend/              （未移植）原项目的 React 管理界面
tools/fetch_model.py       按白名单下载 ONNX int8 编码器
tools/arm64_probe/         老 ARM 兼容性预检（QEMU_CPU 模拟 + 真机验收）
tools/                     评测与基准脚本（直接调库，独立进程，不与 REST 共存）
tests/                     测试
```

## 已知限制

* **MCP 无法把图片交给模型**——这是客户端生态问题，不是本仓库的实现缺陷。图片改为
  `query` 返回的 HTTP URL（人可点开），要真正让模型看到图需要额外方案（入库时生成
  图像描述、客户端插件把图作为用户消息重新注入、或换认 `audience` 注解的客户端）。
* **容器里 `query(image_path=...)` 读的是 MCP 服务端的路径**：客户端机器上的文件
  它读不到。容器部署请用 `image_base64`，或把图片放进挂载给 MCP 容器的共享目录。
* **图片 URL 在 dataManager 部署下是对外可达的**：`http://<SERVER_IP>/api/v1/vl-images/...`，
  经 fastapi-core 两跳转发（见「在 dataManager 里」一节）。**单独跑本项目时**它仍指向
  `EMBEDDING_PUBLIC_URL`（默认是内网地址 `http://vl-embedding-api:8001`），浏览器打不开。
* **图片编码是主要瓶颈**：每张图约 2–5 秒（图像一律 patch 到 `max_soft_tokens × 9` 个 token）。
  可用 `EMBEDDING_MAX_SOFT_TOKENS=70` 换速度（约快 2.4 倍），质量影响需自行评测。
* **数据 schema 已变更**（AST 节点 + 双存储），旧集合无法复用，**必须重新入库**。
  Qdrant 本地模式用 `pickle` 持久化 payload，旧 payload 里含已删除模块的枚举类型，
  读取会直接抛 `ModuleNotFoundError`；新的 `NodeChunk.to_payload()` 只写内建类型，不会再出现该问题。
* 目前仅支持文本与图片；视频/音频未接入（模型自带视频/音频塔，未封装）。
* **未接入重排序模型**。原 `src/qwen3_vl_reranker.py`（Qwen3-VL-Reranker-2B，4bit + CUDA）
  与纯 CPU 边缘目标冲突，已移除；`src/reranker.py` 保留协议与装配点
  （`set_reranker()` / `ContextRetriever(reranker=...)`），默认 `NoOpReranker`，
  检索行为与接入前完全一致。
