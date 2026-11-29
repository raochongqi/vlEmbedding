# vlEmbedding

多模态文档向量化与检索：把 PDF / DOCX / XLSX / Markdown / 图片转成 **Markdown AST**，按语义节点分块并生成
嵌入向量，存入 **Qdrant（向量）+ SQLite（原文）** 双存储，自带**网页界面**，并提供 REST / MCP / CLI 三种调用方式。

## 架构

```
文件 ──file_transform──▶ Markdown ──md_ast──▶ AST 树 ──transforms──▶ 叶子节点 ──▶ NodeChunk
                                                                          │
                                          ┌───────────────────────────────┤
                                          ▼                               ▼
                              Qdrant：向量 + 元数据              doc_store：压缩后的原文
                              （不含图片 base64）                （按 char 偏移切片取用）

浏览器页面 (/)  ──HTTP──┐
MCP (:8103)    ──HTTP──┼──▶ REST (:8001) ──▶ Qdrant + doc_store + Embedder
CLI            ──HTTP──┘     存储的唯一所有者
```

页面就是 REST 进程自己吐出来的静态产物（同源，因此没有 CORS 这一层配置）；MCP 与 CLI 都是它的
HTTP 客户端。`tools/` 下的评测脚本例外，它们直接调库、独立进程。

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

## 页面（自带界面）

浏览器打开 `http://<主机>:8001/` 就是界面 —— 它由 REST 进程同源托管（`web/frontend/dist`），
所以页面与接口永远是同一个版本、同一台机器，不存在"前端连不上后端"这层配置。

左侧导航三屏：

| 屏 | 能做什么 |
| --- | --- |
| **检索** | 输入要查的内容（可加块类型 / 资料过滤、检索增强开关），看命中块的分数、来源文件、面包屑、正文与图片缩略 |
| **资料** | 资料清单（文件名 / 类型 / 知识块数 / 原文长度 / 入库时间）、上传（SSE 两条事件：`processing` → `done`/`error`，进度条据此显示阶段）、删除（二次确认写明会消失多少知识块）、详情（解析后的 Markdown 原文） |
| **库信息** | 集合、向量维度、知识块数、原文数、存储位置 |

界面上没有「集合」这个概念：页面固定只操作 `default`（CLI 与 MCP 仍可指定别的集合）。
入库与删除都是**不可撤销**的（原件不入库），因此删除入口在行内、确认框写明影响面。

前端是 Vite + React + ant design，开发时：

```bash
cd web/frontend
npm install
npm run dev        # 5173，`/api` 反向代理到本机 8001
npm run build      # 产出 dist/，REST 进程启动时自动挂到 "/"
```

`dist/` 与 `node_modules/` 都不进 git（见 `.gitignore`）：镜像里由 Dockerfile 的阶段 0 重新构建。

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

* `delete_file` 的注册已注释掉 —— "删哪一份"是人该拍的板，不该由模型在一次对话里决定；
  删除请走页面，或 `DELETE /api/admin/files/{file_id}`。要恢复就把 `src/mcp_server.py`
  里那段 `@mcp.tool(...)` 取消注释。
* `add_file` 的注册已注释掉 —— agent 写入的可靠性还没验证过（重复入库、并发写、错类型都会留下垃圾），
  入库请走页面或 `POST /api/admin/files`。要恢复就把 `src/mcp_server.py` 里那段
  `@mcp.tool()` 取消注释。
* `clear_collection` 直接删掉了 —— 它一次抹掉整个库，交给 agent 太危险。

本服务**自带** MCP 端点，不需要任何父级聚合器：容器里发布 `:8103`，客户端直接连
`http://<主机>:8103/mcp`。要把它挂进别的 MCP 聚合器（例如 fastmcp 的 `create_proxy`），
指向同一个 URL 即可 —— 工具语义只有这一份，不复制。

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

交互文档在 `/docs`，健康检查 `GET /health`（返回后端名与向量维度），
机器可读的元信息在 `GET /meta`（`/meta` 是**原来的** `/`：`/` 现在给页面用）。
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

**单镜像、双进程** —— 一个 `Dockerfile` 一个镜像，两种跑法只差 `command`；仓库根的
`docker-compose.yml` 把它们编排成一条命令：

```bash
docker compose up -d --build      # 起 api(8001) + mcp(8103)
docker compose ps                 # 两个都应是 healthy
```

| 服务 | command | 端口（宿主） | 说明 |
| --- | --- | --- | --- |
| `api` | `python -m web.backend.main`（镜像默认 CMD） | 8001 | 存储的唯一所有者 + 页面；数据在 `vl_embedding_data` 卷 |
| `mcp` | `python mcp_server.py` | 8103 | 纯 HTTP 代理，不加载模型、不打开 Qdrant、不挂数据卷 |

构建产物里包含三样：**前端 `dist/`**（node 阶段构建）、Python venv（uv `--frozen`）、**模型**
（`models/gemmaEmbedding/` → `/model`）。所以：

```bash
python tools/fetch_model.py --out models/gemmaEmbedding   # 518MB，仅首次/换机器
docker compose up -d --build
```

要点：

* **模型从源码树 COPY**，并在构建期用 `tools/fetch_model.py --check-only` 校验齐全性 ——
  缺文件是**构建失败**，不是等容器起来才发现。`models/` 不进 git，按部署资产放磁盘上。
  代价：每次构建要向守护进程传 518MB 构建上下文。
* **不装 torch**：`Gemma4ImageProcessorPil` 替掉了强制要求 torch 的 `AutoImageProcessor`，
  最终嵌入余弦相似度 0.99999993（文本路径逐比特一致）。镜像因此小一个数量级。
* **端口对外发布**（8001 / 8103）：这是"独立项目"的一部分 —— 页面给人看、REST 给程序调、MCP 给 AI 客户端连。
  不想暴露给局域网时，把 compose 里的 `ports` 改成 `127.0.0.1:8001:8001` 这种绑定形式即可。
* **MCP 的图片 URL 要用外网地址**：`query` 返回的图片是绝对 URL，由 `EMBEDDING_PUBLIC_URL` 拼出
  （compose 里默认 `http://127.0.0.1:8001`）。MCP 客户端在别的机器上时，把它设成那台机器能访问的地址：
  `VL_EMBEDDING_PUBLIC_URL=http://192.168.1.10:8001 docker compose up -d`。
  页面本身不受影响 —— 页面里的图片是浏览器按自己的 origin 拼的。
* **部署目标是低于 ARMv8.2-A 的老 arm64**：已用 QEMU 的 `QEMU_CPU=cortex-a53/a72`
  模拟出没有 dotprod/FP16 的 CPU（并用 `AT_HWCAP` 做控制组证明该变量确实生效），
  在 arm64 容器里跑通**完整 Embedder**（文本向量与图片向量都是 512 维、已归一化、
  无 Illegal instruction）。真机首部署建议再跑一次
  `tools/arm64_probe/acceptance.py`（见 `tools/arm64_probe/README.md`），或直接用镜像做一行自检：

  ```bash
  docker run --rm --entrypoint python vl-embedding:latest -c "
  import onnxruntime, numpy as np
  print('ort', onnxruntime.__version__)
  s = onnxruntime.InferenceSession('/model/onnx/model_quantized.onnx', providers=['CPUExecutionProvider'])
  out = s.run(None, {'input_ids': np.ones((1, 8), dtype=np.int64),
                     'attention_mask': np.ones((1, 8), dtype=np.int64),
                     'image_features': np.zeros((0, 512), dtype=np.float32),
                     'video_features': np.zeros((0, 512), dtype=np.float32),
                     'audio_features': np.zeros((0, 512), dtype=np.float32)})
  print('sentence_embedding', out[1].shape, 'finite', np.isfinite(out[1]).all())
  "
  ```

  打印出 `finite True` 就说明这台机器的 CPU 能跑；若以 `Illegal instruction` 退出，
  按 `tools/arm64_probe/README.md` 里的备选方案处理。

## 验收（起容器之后）

```bash
# 1) 两个容器都健康
docker compose ps

# 2) 页面：浏览器打开 http://<主机>:8001/ —— 应看到左侧导航（检索 / 资料 / 库信息）
curl -s -o /dev/null -w '%{http_code}\n' http://<主机>:8001/        # 200

# 3) 接口与元信息
curl -s http://<主机>:8001/health | head -c 200
curl -s http://<主机>:8001/meta

# 4) MCP：应只有 query / get_collection_info 两个只读工具
curl -s -X POST http://<主机>:8103/mcp \
  -H 'Accept: application/json, text/event-stream' -H 'Content-Type: application/json' \
  -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"cli","version":"1"}}}'
```

## 评测与测试

```bash
uv run python -m pytest tests -q                 # 210+ 项测试（快速，不需要起服务）
# 注意用 `python -m pytest`（不是 `pytest`）：后者不会把 cwd 放进 sys.path，`import src` 会失败

# MCP 端到端：需要 REST 与 MCP 两个进程（--spawn-rest 可自动拉起 REST）
python test_mcp_server.py --spawn-rest          # 35 项断言，含图片 URL 真实可取的验证

# 前端（Vite + antd）单元测试与构建
cd web/frontend && npm test && npm run build

python tools/make_eval_corpus.py --out eval_corpus    # 生成含图表的合成语料
python tools/ab_eval.py --docs eval_corpus/docs \
                        --queries eval_corpus/queries.jsonl   # 检索评测（标注查询）
```

## 目录结构

```
cli.py                     命令行入口（REST 客户端）
mcp_server.py              MCP server 入口（REST 代理）
Dockerfile                 三阶段：前端构建 → Python 依赖 → 运行时（单镜像双进程）
docker-compose.yml         独立部署编排（api / mcp，端口 8001 / 8103，一个数据卷）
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
web/frontend/              页面（Vite + React + ant design），构建产物由 REST 同源托管到 "/"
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
* **MCP 返回的图片 URL 取决于 `EMBEDDING_PUBLIC_URL`**：它是给"人在别处点开"用的地址，
  默认 `http://127.0.0.1:8001`，只在 MCP 客户端与服务同机时可用；跨机器请设成真实可达地址。
  页面里的图片不受影响（浏览器按页面 origin 拼）。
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