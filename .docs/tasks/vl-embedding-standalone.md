# 任务文档：vl-embedding-standalone

任务序号：02（仓库 vlEmbedding；状态文档见 dataManager `.docs/00-STATUS.md`）

状态：进行中
分支：`task/vl-embedding-standalone`
worktree：`F:\programing\vlEmbedding_wt\vl-embedding-standalone`

---

## §0 原始材料

<!-- parent 贴：用户原话逐字 + 时间 + 作品件路径。不写需求、不写方案、不做事实核对。 -->

```
用户原话（2026-11-29T16:18，Asia/Shanghai）：
「/subagent-driven-dev 简单查看dataManager项目和F:\programing\vlEmbedding项目的基本情况。vlEmbedding原本计划作为dataManager项目的子项目集成，但现在打算把它做成自身包含一个简单页面、mcp、http端口的独立项目，任务：1.可参考dataManager项目原本的mcp和http接口，为vlEmbedding项目实现自己的mcp http调用，2.为vlEmbedding项目实现一个前端页面，风格为ant design，3.完全移除dataManager项目的vlEmbedding相关集成。除了侧边栏的一个跳转入口。使得：vlEmbedding项目自身可打包为容器、可访问页面、可使用http/mcp远程调用」

作品件：无
```

任务路由（parent 记，不是需求）：本工作区只覆盖 vlEmbedding（分支基线 main @ de9869c）。dataManager 的移除/入口改造由任务 task/vl-embedding-decouple 负责；dataManager 的 mcp/http 接口可只读参考 F:\programing\dataManager（尤其 mcp-server/ 与 fastapi-core/ 的 knowledge 网关）。

## §1 任务书与规划

### 1.0 定级与目标

定级：**T3** —— 新增一个前端工程（Vite / React / antd）+ 后端静态托管 + 容器构建链，跨 Python / Node / Docker 三层，
预计改动 20+ 文件；按两期走，每期自己过 T2 闸。

目标：把 vlEmbedding 变成一个不依赖 dataManager 的独立服务——浏览器打开 `http://<主机>:8001/` 就是能搜、能传、能删的界面，
`:8001` 的 HTTP API（页面同端口）与 `:8103` 的 MCP 端点可被外部直接调用，`docker compose up` 一条命令把两者起起来。

### 1.1 需求（每条带来源）

- R1 服务根地址打开就是界面；控件用 ant design（按钮 / 表格 / 输入 / 进度 / 抽屉都用 antd 组件，不手搓样式库）。 [→ 用户原话 2026-11-29T16:18]
- R2 只做「简单页面」：一屏内完成检索与资料管理，不引入登录、权限、多页面路由。 [→ 用户原话 2026-11-29T16:18]
- R3 入库与删除能在页面上完成（否则页面离不开 dataManager 的界面）。 [→ 用户原话 2026-11-29T16:18]
- R4 仓库根一条命令把 api 与 mcp 起成容器，不依赖 dataManager 的编排 / nginx / 网关。 [→ 用户原话 2026-11-29T16:18]
- R5 HTTP 端口对外可达，外部程序能直接调本项目的 REST。 [→ 用户原话 2026-11-29T16:18]
- R6 MCP 端口对外可达，MCP 客户端能直接连本项目，不经 dataManager 的 mcp-server 挂载。 [→ 用户原话 2026-11-29T16:18]
- R7 仓库内不再保留「必须接进 dataManager 才能用」的前置（图片出口、端口、MCP 形态都由本项目自己承担）。 [→ 用户原话 2026-11-29T16:18]
- R8 页面布局采用左侧导航（检索 / 资料 / 库信息各占一屏），标题与统计行在内容区顶部。 [→ 用户原话 2026-11-29T17:12]
- R9 页面功能 = 检索（文本 + 块类型/资料过滤 + 检索增强开关）+ 结果列表（分数 / 面包屑 / 正文 / 图片缩略 / 查看详情）+ 资料表格（详情 / 删除）+ 上传（SSE 进度）+ 库信息条（资料数 / 知识块数 / 维度）。 [→ 用户原话 2026-11-29T17:12]
- R10 首页 `/` 给页面，原 JSON 元信息移到 `/meta`。 [→ 用户原话 2026-11-29T17:12]
- R11 MCP 保持 2 个只读工具（query / get_collection_info），不恢复 add_file / delete_file。 [→ 用户原话 2026-11-29T17:12]
- R12 删除本仓库的 dataManager 专用材料：`deploy/`、`tools/datamanager_relay_check.py`、`tools/mcp_shell_probe/`。 [→ 用户原话 2026-11-29T17:12]
- R13 端口：REST 与页面同在 8001，MCP 宿主端口 8103。 [→ 用户原话 2026-11-29T17:12]

外观：有 .docs/design/vl-embedding-standalone/variant-b.html

```
design: .docs/design/vl-embedding-standalone/variant-b.html
sha256: 9e1f9a8ebf26bc30d591cf67ac715bde2de6c93962b4164fe1cd7f26929e1e55
viewport: 1440x900
approved_at: 2026-11-29T17:12:00+08:00
approved_by: 用户
approved_quote: 「行，按你的推荐」
coverage: 左侧导航外壳 + 检索页（标题/统计行/检索条/过滤行/增强开关/结果列表）。资料页表格形态沿用 variant-a.html 同一张表格（B 未单独绘制该页）；未覆盖：上传进度、删除确认框、详情抽屉、空库、报错态、窄屏
```

比对说明：`variant-b.html` 是布局与外壳的唯一依据；`variant-a.html` 只用于「资料表格」这一块的形态（它的外壳不采用）。

### 1.1b 裁定记录（2026-11-29T17:12）

用户原话「行，按你的推荐」。五条建议全部采纳并已改写成 R8–R13：布局 B、功能清单照 §1.1 R9、
`/` 给页面、MCP 保持只读、删掉本仓库的 dataManager 材料；另由 parent 转达：MCP 宿主端口 8103。

### 1.2 事实核对

> 本仓库无 `.docs/subagent-overlay.md`，按技能缺省执行（无 overlay）；门禁 = `uv run python -m pytest` + `npm run build` + `npm run test`。
>
> 下面关于 `web/backend/main.py` 的行号是**改前**状态；第 1 步之后该文件行号整体 +1（`/meta` 在 95、`mount_frontend` 在 129、调用在 148）。

- 前端工程不存在：`git ls-files | Select-String '^web/frontend/'` → 无输出；`README.md:418` 写「web/frontend/（未移植）原项目的 React 管理界面」。
- 托管管道已预留但无产物：`web/backend/main.py:120-122` 在 `web/frontend/dist` 存在时 `StaticFiles(..., html=True)` 挂到 `/`；
  `.gitignore:63` 已忽略 `/web/frontend/node_modules/`。
- 根路由 `/` 现在返回 JSON：`web/backend/main.py:94`；`/health` 在 `web/backend/main.py:100`；断言这条 JSON 的测试是 `tests/test_web_api.py:109`。
- REST 端点齐备（页面所需全部有）：`web/backend/routers/admin.py:51`（POST files，SSE）、`:113`（GET files）、`:150`（GET file 详情）、
  `:185`（DELETE file）、`:218`（GET collections）、`:231`（DELETE collection）；`web/backend/routers/user.py:37`（POST query）、
  `:174`（GET node）、`:205`（GET node image）、`:237`（GET collection）。
- 图片 URI 是**相对**路径，绝对化由客户端做：`web/backend/routers/user.py:33`；MCP 侧补绝对 URL 在 `src/mcp_server.py:273`。
- MCP 已能独立启动、工具面 2 个只读：入口 `mcp_server.py`（`--mode streamable-http|stdio`）；`src/mcp_server.py:68` `stateless_http=True`；
  `query` 在 `src/mcp_server.py:156`、`get_collection_info` 在 `src/mcp_server.py:295`；`delete_file` 的装饰器在 `src/mcp_server.py:330` 是注释态，
  函数体仍在 `src/mcp_server.py:338`；`add_file` 整段注释在 `src/mcp_server.py:120`。`test_mcp_server.py:47` 把「2 个只读工具」写死为断言。
- 镜像没有前端构建阶段：`Dockerfile:32`（python builder）、`Dockerfile:50`（runtime）、`Dockerfile:79-81` COPY `src/` `web/` 等；
  `EXPOSE 8001 8103`（`Dockerfile:107`）。`.dockerignore:29` 排除 `deploy/`、`.dockerignore:32` 排除 `tests/`。
- 自带编排缺失：`deploy/docker-compose.fragment.yml:1` 写明是「抄进 dataManager/docker-compose.yml」的片段；仓库根无 `docker-compose.yml`。
- 端口默认：REST `web/backend/config.py:56` = 8001；MCP 默认 8101（`src/mcp_server.py:67`），容器里由 Dockerfile 改成 8103。
- CORS 只放 localhost:5173 / 3000（`web/backend/config.py:60`）——页面同源托管，不依赖它。
- 工具链实测：node v24.11.1 / npm 11.6.2（registry = npmmirror）/ uv 0.11.29 / docker 29.1.3。
- 技术栈实测（`.dsh-tmp/vl-embedding-standalone/smoke`，antd 6.4.4 + react 19 + vite 7.3.8）：`npm install` 134 包约 2 分钟，
  `vite build` 6.75s，产物 `index-*.js` 897 KB（gzip 289 KB）。

### 1.3 范围

**文件所有权（第一期）**

- 新增 `web/frontend/`：`package.json`、`package-lock.json`、`tsconfig.json`、`vite.config.ts`、`index.html`、`src/**`（含 `*.test.ts`）
- 新增 `docker-compose.yml`（仓库根）、`tests/test_static_page.py`
- 修改 `web/backend/main.py`、`tests/test_web_api.py`、`Dockerfile`、`.dockerignore`、`README.md`

**文件所有权（第二期，R11/R12 已裁定）**

- 删除 `deploy/**`、`tools/datamanager_relay_check.py`、`tools/mcp_shell_probe/**`
- 修改 `src/mcp_server.py`（注释与工具面）、`test_mcp_server.py`、`tests/test_mcp_proxy.py`、`README.md`

**禁止触碰**

- `F:\programing\dataManager\**`（那是 task/vl-embedding-decouple 的活）、`F:\programing\vlEmbedding\**`（主仓，parent 的地盘）
- `.docs/tasks/` 里 §0 与 §2 以下、`.docs/investigations/` 已写内容（只追加）
- `src/` 的业务代码（本期只允许动 `src/mcp_server.py` 的注释/注册态）；`models/`（只读部署资产，不进 git）

**预计时长**：第一期 8 小时、第二期 3 小时（止损：超过 2 倍即报 parent）

**影响面**：HTTP 公开面新增静态托管与 `/meta`；无业务接口签名变更；`GET /` 的 JSON 消失（已知消费者只有 `tests/test_web_api.py:109`）；
`REST /api/**`、`/health`、`/docs`、MCP 工具清单不变；镜像构建时间 +1~2 分钟；镜像体积基本不变（node 阶段不落最终镜像）。

### 1.4 结构动作（宏观）

选中：**建接口**，因为人侧界面在本仓库里没有任何抽象（dataManager 的页面在另一个仓库、且是 Next.js），
而「独立项目要有一个页面」意味着这条通道必须在本仓库里有个自己的落点；不做更彻底那档（搬 dataManager 的 Next.js 页面）的代价，
是把 Next.js + TanStack Query + zod + ag-grid 一整套与「简单页面」无关的依赖引进一个 512 维向量服务。

| 由谁吸收 | 什么时候 | 必须写出来 |
|---|---|---|
| **建接口** | 人侧界面从无到有 | 新模块 `web/frontend/`（职责：唯一的人侧界面，只经 REST 说话）；对外签名：无 Python 符号，唯一客户端是 `web/frontend/src/api.ts`；调用方：浏览器 |
| **建接口（小）** | `/` 的所有权从 JSON 让给页面 | 新增 `mount_frontend(app, dist_dir) -> bool`（`web/backend/main.py`），把「dist 存在才挂载」从模块级副作用改成可测函数；`GET /` → 页面，`GET /meta` → 原 JSON |
| **建接口（编排）** | 本项目第一次有自己的部署入口 | 新文件根 `docker-compose.yml`：services api / mcp，端口 8001 / 8103 对外，`/data` 卷归 api |

**三件必答**

1. **缝在哪**——改页面外观/交互落在 `web/frontend/src/App.tsx` 与 `src/components/`；改 REST 契约落在 `web/frontend/src/api.ts` +
   `web/backend/routers/`；改部署落在根 `docker-compose.yml` 与 `Dockerfile`。三处都是具体文件，不是「前端部分」。
2. **公开符号怎么变**——新增 `mount_frontend()`（唯一新增的 Python 公开符号）；`GET /` 改为页面、其 JSON 移到 `GET /meta`；
   删除符号：无；MCP 工具清单：本期不变。
3. **选「不建」的部分**——没有。本期两块都是「没有这个抽象」，不属于一次性脚本或即将删除的东西。

### 1.5 实现步骤（微观）

**第一期**

| # | 做什么（单元） | 动哪里 | 依赖 |
|---|---|---|---|
| 1 | 抽 `mount_frontend(app, dist_dir)`；`GET /` 的 JSON 改挂 `/meta` | `web/backend/main.py:94`、`web/backend/main.py:120` | — |
| 2 | 新增静态托管测试；改根路由断言 | `tests/test_static_page.py`（新）、`tests/test_web_api.py:109` | 1 |
| 3 | 前端工程骨架（能 `npm run build`） | `web/frontend/{package.json,tsconfig.json,vite.config.ts,index.html,src/main.tsx}` | — |
| 4 | 前端数据层：REST 客户端、SSE 解析、错误映射、格式化 | `web/frontend/src/{api.ts,sse.ts,format.ts,types.ts}` | 3 |
| 5 | 页面与组件：检索、结果列表、资料表格、上传、详情、删除确认 | `web/frontend/src/App.tsx`、`web/frontend/src/components/**` | 4 |
| 6 | 前端单测（映射 / SSE / URL / 校验） | `web/frontend/src/*.test.ts` | 4 |
| 7 | 镜像加 node 构建阶段；排除 node_modules 出构建上下文 | `Dockerfile:79`、`.dockerignore:29` | 3 |
| 8 | 根编排 + README「独立部署」一节 | `docker-compose.yml`（新）、`README.md` | 7 |

**第二期**（Q5/Q4 裁定后）

| # | 做什么（单元） | 动哪里 | 依赖 |
|---|---|---|---|
| 9 | 删 dataManager 专用材料与其引用 | `deploy/**`、`tools/datamanager_relay_check.py`、`tools/mcp_shell_probe/**`、`README.md` | 用户裁定 Q5 |
| 10 | `src/mcp_server.py` 的「挂在 dataManager 只读面后面」注释改成独立理由（工具面按 Q4 定） | `src/mcp_server.py:23`、`src/mcp_server.py:330` | 用户裁定 Q4 |
| 11 | 跟着改 MCP 断言与 README 的 MCP 段 | `test_mcp_server.py:47`、`tests/test_mcp_proxy.py:109`、`README.md` | 10 |

### 1.6 容易错忘漏的地方

1. **StaticFiles 挂 `/` 顶不掉已注册的根路由**：`web/backend/main.py:94` 的 `/` 在 `:122` 之前注册，先匹配先赢。
   只加挂载不改根路由，浏览器打开看到的还是那段 JSON——第一步必须同时改两处。
2. **依赖装错地方**：node_modules 必须落在本 worktree 的 `web/frontend/` 内，`uv sync` 的本 .venv 也在这里。
   指向主仓会把主仓的 `tsc`/`vite` 顶掉（`references/failure-modes.md` #12 的原型事故）。
3. **上传是 SSE 流**：浏览器里 axios 给不出响应体流，必须 `fetch` + `ReadableStream`；解析要按 `\n\n` 切事件，
   并容忍「一次读到半个事件」（否则大文件上传时 done 事件会丢）。
4. **上传成功以 done 事件为准**：`web/backend/routers/admin.py:90` 才发 `done`，`:100` 发 `error`；POST 返回不代表入库成功。
5. **图片是相对路径**（`web/backend/routers/user.py:33`）：页面用 `window.location.origin` 拼，硬编码 8001 会在换端口/反代后 404。
6. **单页无路由**：不要用 BrowserRouter——`StaticFiles(html=True)` 对未知路径返回 404，刷新深链就白屏。
7. **antd 6 的 `message`/`modal` 要用 `App.useApp()`**：静态方法拿不到主题上下文，React 19 下还会告警。
8. **容器里 npm 要走内网镜像**：与现有 uv 走清华镜像一致，node 阶段用 npmmirror，否则离线/内网构建直接失败。
9. **`docker build` 需要 `models/gemmaEmbedding`**（`Dockerfile:71`），本 worktree 没有（`.gitignore` 排除）。
   本机验证用目录 junction 指到主仓 `models`，验完删除，绝不提交。
10. **集合不存在时 REST 返回 404 而不是空列表**（`web/backend/routers/user.py:57`）：空库页面要按「空库」渲染，不能当错误炸红。

### 1.7 验收标准 → 测试

| AC | 测试名（外观任务可加截图名） |
|---|---|
| AC1 浏览器打开 `/` 得到页面（不是 JSON） | `tests/test_static_page.py::test_root_serves_index` |
| AC2 静态资源可取、未知路径 404 | `tests/test_static_page.py::test_asset_and_unknown_path` |
| AC3 原 `/` 的元信息在 `/meta`，字段一个不少 | `tests/test_web_api.py::TestMeta::test_meta` |
| AC4 资料表格显示 文件名/类型/知识块/大小/时间，与 GET /api/admin/files 一致 | `web/frontend/src/materials.test.ts::maps_file_rows` |
| AC5 上传进度可见，done 后列表出现该文件与其知识块数 | `web/frontend/src/sse.test.ts::parses_split_events` + `after-upload.png` |
| AC6 检索结果显示 分数/来源文件/面包屑/正文；空结果给明确文案 | `web/frontend/src/api.test.ts::builds_query_body` + `after-search.png` |
| AC7 结果里的图片按当前 origin 打开 | `web/frontend/src/api.test.ts::image_url_uses_origin` |
| AC8 删除有确认框并写明会消失多少知识块，删完列表刷新 | `web/frontend/src/delete.test.ts::confirm_text_counts_blocks` + `after-delete.png` |
| AC9 服务端报错（不支持类型 / 空库 404）页面显示服务端原话，不白屏 | `web/frontend/src/api.test.ts::maps_error_message` + `after-error.png` |
| AC10 容器：`docker compose up -d` 后 `/`、`/health`、MCP `/health` 都可访问 | 手工：`docker compose ps` + `curl -I` |
| AC11 MCP 工具清单不变（2 个只读） | `test_mcp_server.py` 现有断言（不改） |

### 1.8 参考与交付

- 参考（只读）：`F:\programing\dataManager\frontend\domains\knowledge\**` —— 六个端点的交互先例、上传队列与删除确认的文案口径；
  `F:\programing\dataManager\fastapi-core` 的 knowledge 网关 —— 它证明 REST 已经足够支撑页面，页面不需要网关。
- 参考（本项目内）：`README.md` 的 REST / MCP / Docker 三节（现状的唯一纪实）、`web/backend/routers/`（契约真身）。
- 交付物：`web/frontend/**`（代码 + 单测 + 构建产物路径说明）、`web/backend/main.py`、`tests/test_static_page.py`、
  `Dockerfile`、`.dockerignore`、`docker-compose.yml`、`README.md`；外观验收时加 4 张同视口截图（上传 / 检索 / 删除 / 报错）。


---

## §2 编写结果

### 2.1 改动清单

**后端**

| 文件:行 | 为什么 |
|---|---|
| `web/backend/main.py:95` | `GET /` 的 JSON 改挂 `/meta`——首页让给页面（R10） |
| `web/backend/main.py:126-148` | 新增 `mount_frontend(app, dist_dir)`；把「dist 存在才挂载」从模块级副作用改成可测函数，并在主应用末尾调用 |
| `web/backend/main.py:14` | 模块文档跟着改（原来写的是 `GET /`） |
| `tests/test_static_page.py`（新，5 条） | 静态托管的四条行为 + 一条「主应用真的接了」的接线测试 |
| `tests/test_web_api.py:107` | 原 `test_root` 改为 `test_meta`，断言 `/meta` |

**页面（`web/frontend/`，25 个文件，构建产物不进 git）**

| 文件 | 为什么 |
|---|---|
| `package.json` / `package-lock.json` | antd 6 + React 19 + Vite 7 + vitest；lock 进 git，容器里 `npm ci` 才可复现 |
| `tsconfig.json` / `vite.config.ts` / `index.html` / `src/main.tsx` | 骨架；开发期 `/api` 反代到 8001，构建输出 `dist/` |
| `src/App.tsx` | 三视图共用一份资料清单 + 两个抽屉；`ConfigProvider` 关掉中文按钮自动加空格（设计件是「检索」而不是「检 索」） |
| `src/api.ts` | 唯一 REST 客户端：8 个端点、错误原文透出、图片 URL 按 origin 补全、入库走 SSE |
| `src/sse.ts` | 入库事件流解析：增量拼帧、多行 `data`、心跳注释、`stage` 判别（认不出就报错） |
| `src/materials.ts` / `src/format.ts` / `src/constants.ts` / `src/types.ts` | 表格行映射、删除确认文案、格式化、预检常量、契约类型 |
| `src/components/AppShell.tsx` | 左侧导航外壳（设计件 variant-b：侧栏 208px、统计三行） |
| `src/components/SearchView.tsx` / `ResultList.tsx` | 检索表单与结果行（分数、来源、面包屑、标签、正文、缩略图） |
| `src/components/MaterialsView.tsx` | 资料清单 + 串行上传队列 + 删除二次确认 |
| `src/components/MaterialDetailDrawer.tsx` / `NodeDetailDrawer.tsx` | 资料详情、知识块详情 |
| `src/components/LibraryView.tsx` | 库信息（集合 / 维度 / 块数 / 原文数 / 存储位置） |
| `src/*.test.ts`（5 个文件 19 条） | 见 2.2 |

**容器 / 编排 / 文档**

| 文件:行 | 为什么 |
|---|---|
| `Dockerfile:33-48` | 新增 node 阶段：`npm ci`（走 npmmirror）+ `npm run build` |
| `Dockerfile:103` | 把 `dist/` 拷到运行时 `web/frontend/dist`，由 FastAPI 同源托管 |
| `.dockerignore:28-34` | 排除 `web/frontend/node_modules`、`dist`、`.dsh-tmp`、`.docs`（否则构建上下文会带上宿主机依赖） |
| `docker-compose.yml`（新） | 独立编排：api 8001（页面 + REST）、mcp 8103、数据卷只归 api（R4/R13） |
| `README.md:142` | 新增「页面（自带界面）」：三屏各能做什么、前端怎么开发 |
| `README.md:169` | MCP 一节改成「自带端点」，删掉 dataManager 套壳的理由（R11） |
| `README.md:215` | REST 一节补 `/meta` 与「`/` 是页面」 |
| `README.md:268` | Docker 一节改成 `docker compose up -d --build`，端口对外、图片对外地址、老 ARM 一行自检 |
| `README.md:327` | 新增「验收（起容器之后）」四条命令 |
| `README.md:363` / `:391` | 目录结构补 `web/frontend`、`docker-compose.yml`；已知限制里的图片 URL 改成独立部署口径 |

**第二期：去掉 dataManager 专用材料与措辞（R11/R12）**

| 文件 | 为什么 |
|---|---|
| 删除 `deploy/README.md`、`deploy/docker-compose.fragment.yml`、`deploy/mcp-server-shell.md` | 这三份是「抄进 dataManager」的粘贴素材，独立后没有读者 |
| 删除 `tools/datamanager_relay_check.py` | 它验收的是 dataManager 网关 + 套壳链路，那条链路已不存在 |
| 删除 `tools/mcp_shell_probe/`（4 个文件） | 同上：它证明的是「被 dataManager 的 mcp-server 挂载」这件事 |
| `src/mcp_server.py:23`、`:319` | 「挂在 dataManager 只读面后面」改成独立理由（删除留给人，工具面仍 2 个只读） |
| `test_mcp_server.py:47`、`:375`、`tests/test_mcp_proxy.py:109` | 注释同步（断言不变，仍钉住「2 个只读工具」） |
| `src/config.py:45`、`Dockerfile:55` | 去掉 dataManager 措辞 |
| `tools/arm64_probe/README.md:3`、`:83` | 同上；原来指向已删的 `deploy/README.md` 第 7 节，改成指 README 的 Docker 一节（自检命令已搬过去） |

### 2.2 新增/修改的测试及其守住的行为

| 测试 | 守住什么 | 变异证据（改坏后红在哪条） |
|---|---|---|
| `test_static_page.py::test_root_serves_index` | `/` 返回页面本身而不是 JSON | M1（删掉 `app.mount`）→ `assert 404 == 200` |
| `test_static_page.py::test_asset_and_unknown_path` | 资源可取、未知路径 404（单页无路由） | M1 → 红 |
| `test_static_page.py::test_api_routes_win_over_mount` | 挂载到 `/` 不会吃掉 `/api/**` | M1 → 红 |
| `test_static_page.py::test_missing_dist_is_not_mounted` | 没构建时不挂载、`/` 保持 404 | —（守 `False` 分支） |
| `test_static_page.py::test_real_app_mounts_page_when_dist_exists` | **主应用真的调用了** `mount_frontend` | M2（注释掉末尾调用）→ 1 failed / 4 passed，只有它红 |
| `test_web_api.py::TestMeta::test_meta` | 元信息在 `/meta`，字段不变 | —（原来是 `test_root`） |
| `sse.test.ts::parses_split_events` | 一次读到半个事件也能拼回来 | 见 M3 |
| `sse.test.ts::joins_multi_line_data` | 多行 `data` 用 `\n` 连接 | M3（改成单换行切事件）→ 红 |
| `sse.test.ts::ignores_heartbeat_comments` | 心跳注释不产生假事件 | — |
| `sse.test.ts::rejects_unknown_stage` / `rejects_non_json` | 契约漂移看得见，不静默卡在 0% | — |
| `api.test.ts::builds_query_body` | 请求体字段与后端一致 | — |
| `api.test.ts::omits_empty_filters` | 空过滤不发（否则会被当成一次过滤） | M5（无条件发 `file_id`）→ 2 条红 |
| `api.test.ts::image_url_uses_origin` / `keeps_absolute_url` | 图片按当前 origin 拼，绝对 URL 原样保留 | — |
| `api.test.ts::maps_error_message` | 服务端 `detail` 原话优先，未知异常不吞 | — |
| `materials.test.ts::maps_file_rows` | 行映射（类型大写、长度、时间、空文件名兜底） | M4（`nodeCount` 写 0）→ 红 |
| `delete.test.ts::confirm_text_counts_blocks` | 删除确认写明会消失多少知识块 | — |
| `format.test.ts`（5 条） | 字节/时间/类型/统计行/内嵌图片剥离 | — |

### 2.3 门禁输出

```
$ .\.venv\Scripts\python.exe -m pytest tests/test_static_page.py tests/test_web_api.py -q
39 passed in 383.80s (0:06:23)
exit 0

$ .\.venv\Scripts\python.exe -m pytest tests/test_static_page.py -q
5 passed in 1.44s
exit 0

$ .\.venv\Scripts\python.exe -m pytest tests/test_mcp_proxy.py tests/test_api_client.py -q
37 passed in 7.81s
exit 0

$ cd web/frontend && npm test
Test Files  5 passed (5)
     Tests  19 passed (19)
exit 0

$ cd web/frontend && npm run build        # tsc --noEmit + vite build
dist/assets/index-*.js  1,100.98 kB │ gzip: 353.70 kB
✓ built in 13.87s
exit 0
```

容器（AC10，本机实测）：

```
$ docker build -t vl-embedding .            # 三阶段，成功
$ docker compose up -d
api healthy / mcp healthy
$ curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8001/     -> 200 (text/html)
$ curl -s http://127.0.0.1:8001/meta        -> {"name":"Embedding Web UI","version":"0.1.0","docs":"/docs"}
$ docker exec vl-embedding-api curl -s http://localhost:8001/health
  -> {"status":"ok","backend":"gemma","vector_size":512,"qdrant":"/data/qdrant",...}
$ curl -s http://127.0.0.1:8103/health      -> {"status":"ok","server":"vl-embedding","api_url":"http://api:8001"}
$ MCP initialize 200，serverInfo.name=vl-embedding
$ curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8001/assets/index-*.js  -> 200 (1,101,038 B)
```

### 2.3.1 修复后复跑（G4 第 1 轮）

```
$ .\.venv\Scripts\python.exe -m pytest tests/test_web_api.py tests/test_static_page.py -q
42 passed in 211.43s
exit 0

$ cd web/frontend && npm test
Test Files  5 passed (5)
     Tests  22 passed (22)
exit 0

$ cd web/frontend && npm run build        # tsc --noEmit + vite build
✓ built in 7.70s
exit 0
```

容器复跑（F1/AC10，最终代码）：重建镜像后 `compose up` 两个 healthy；`/` 200 text/html、
`/assets/index-CySB6AZD.js` 200（1,100,813 B，实测字节数）、`/meta` 正常、容器内 `/health` 指向 `/data/qdrant`、MCP `/health` 正常。
详见 §4 末行与 §2.7。

### 2.4 设计一致性（设计件 `.docs/design/vl-embedding-standalone/variant-b.html`，1440x900）

看图助手第一轮（三张图：design.png / after-search.png / after-materials.png）给出的差异，逐项处理：

| 项 | 设计件 | 实现（第一轮） | 处置 |
|---|---|---|---|
| 侧栏统计 | 三行竖排（5 份资料 / 332 个知识块 / 512 维） | 一行横排 | 已改成三行（`format.ts` 返回数组，`AppShell` 逐行渲染） |
| 内容区宽度 | 卡片 x=232→1415（左右留白 24/25） | x=265→1382（居中 + max-width 1120） | 已去掉 max-width，改为 24px 内边距铺满 |
| 两个筛选下拉 | 深色文字 + 实心三角 | 占位符浅灰 + chevron | 已改成「全部…」为真实选项、文字实色；**箭头形状保留 antd 默认 chevron**（见下「已知差异」） |
| 类型 / 块序号标签 | 白底 + 1px 灰描边 + 4px 圆角 | antd 默认灰底无描边 | 已显式设 `background:#fff; borderColor:#d9d9d9; borderRadius:4` |
| 「查看详情」 | 深灰文字 | 蓝色链接 | 已改成 `type="text"`（深色文字按钮） |
| 结果头部计数 + enhanced 徽章 | — | 一致 | 无需处理 |
| 结果行骨架 | — | 一致 | 无需处理 |
| 图片缩略图 | 浅蓝占位色块 | 真实缩略图 | 不算差异：设计件用占位块代表图片 |
| 搜索框填写态 | 未画（空态） | 有值 + 聚焦描边 + 清空按钮 | 设计件未覆盖该状态（见 coverage），不算差异 |
| 资料屏 | 未画（标注「同一张表格」） | 6 列表格 + 上传按钮 | 设计件未覆盖该屏（见 coverage），沿用 variant-a 的表格形态 |

第一轮修完重拍 2 张（检索页、资料页），第二轮看图结论：**见 §2.4.1**。

已知差异（保留，附理由）：

* **筛选下拉的箭头**：设计件画的是实心三角，antd 6 的 Select 用的是 chevron 图标。换掉要覆写组件内部图标 —— 与「控件用 antd」直接冲突，保留库默认。
* **资料表的列名「原文长度」**：设计件写的是「大小」。后端 `content_length` 是解析出来的 Markdown 字符数，不是上传文件的字节数，照抄「大小」会让用户以为在看文件体积。宁可列名不同，不改接口。

截图（各自一张，供审核者分别看；均在 1440 宽下全文截图）：

- 设计件渲染：`.dsh-tmp/vl-embedding-standalone/evidence/design.png`
- 实现·检索页：`.dsh-tmp/vl-embedding-standalone/evidence/after-search.png`
- 实现·资料页：`.dsh-tmp/vl-embedding-standalone/evidence/after-materials.png`
- 实现·上传进度（入库队列：processing → 已入库 13 个知识块）：`after-upload.png`
- 实现·删除确认（写明 13 个知识块会消失、原件不在本系统）：`after-delete.png`
- 实现·服务端报错（坏 docx → 队列里是服务端原话 `File is not a zip file`）：`after-error.png`
- 实现·清单读取失败（三视图共用的红条 + 侧栏不再谎报「0 份资料」）：`after-list-error.png`
- 实现·删除后列表刷新（toast「已删除，移除了 1 个知识块」+ 表格与侧栏同步）：`after-delete-refresh.png`
- 实现·不支持的文件类型（客户端预检提示，列出支持的扩展名）：`after-unsupported.png`
- 实现·空结果文案（AC6：0 条结果时给「换个说法 / 先传资料」两个动作）：`after-empty-search.png`
- 实现·容器首页（容器内 `dist` 产物在跑）：`after-container-page.png`

### 2.4.1 第二轮看图

第二轮看图助手对同一份设计件与重拍的两张实现截图给出的结论：

第一轮之后重拍两张（检索页、资料页）再比对，结论按「是否已修 / 是否属于样张本身的性质」收敛：

| 项 | 第一轮问题 | 复核结果 |
|---|---|---|
| 侧栏宽度与导航 | 侧栏 208 / 选中块 12–194 / 项距 40 | **已修**：实测 `body margin 0`、sider `[0,0,208,900]`、菜单项 `[12,60,183,40]` 与设计件逐项相等（差异根因是缺 `antd/dist/reset.css`，浏览器默认 body 8px 外边距） |
| 内容区左右留白 | 卡片 232–1415 | **已修**：检索卡 `[232,80,1184,126]`、设计件 `[232,111,1184,124]`——左右与宽度一致；top 差 31px 是样张顶部那行「变体 B · …」批注占位，不是布局差异 |
| 「上传资料」按钮多一个图标 | 资料页按钮带上传图标 | **已修**：去掉图标，与设计件同为 96px 宽 |
| 检索输入框 + 按钮 | 实现是连体（Space.Compact，按钮只有右圆角）+ 清空按钮 | **已修**：改成输入框与按钮分离（12px 间距、四角圆角）、去掉清空按钮；按钮 `[1331,101,64,40]` vs 设计件 63×40 |
| 两个下拉宽度与颜色 | 140/200、占位浅灰 | **已修**：120/140；「全部…」改成真实选项（空串不会被 antd 当成已选项），实测内容元素带 `has-value`、文字为实色 |
| enhanced 标签与卡片标题线 | 无描边、结果卡多一条标题分隔线 | **已修**：标签样式实测 `bg rgb(230,244,255) / border rgb(145,202,255) / radius 4px`，与设计件逐值相同；Card 去 title，头部放进正文（无分隔线） |
| 下拉箭头 | 设计件实心三角 / 实现 chevron | **保留**（已知差异，见上） |
| 图片缩略图 | 设计件占位色块 / 实现真实图 | **不算差异**（样张用色块代表图片） |
| 资料页表格 | 设计件未画 | **不算差异**（coverage 已声明未覆盖；表格形态沿用 variant-a） |

第二轮看图助手在 10 分钟内没有返回结论（第一轮约 2 分钟），因此上表的复核由本人用同一视口（1440x900）的 computed style 实测完成：
侧栏/导航/卡片三处与设计件**数值相等**，其余四项按上表逐项修完并重拍。

### 2.5 自审

> 级别：T3（每期按 T2 全套）　跳过：无（两期都执行了写代码 → 自审 → 送审）

1. **变异**：五处变异都红在预期的那条 —— M1 删 `app.mount`（4 红，含 `/` 404）、M2 注释掉主应用调用（只接线测试红，其余 4 条仍绿 → 证明接线测试不是冗余）、
   M3 单换行切 SSE（`joins_multi_line_data` 红）、M4 行映射把 `nodeCount` 写 0（`maps_file_rows` 红）、M5 无条件发 `file_id`（`omits_empty_filters` 红）。
2. **接线**：`web/backend/main.py:148` 的 `mount_frontend(app, FRONTEND_DIST)` 是唯一把产物接上去的一行；删掉它，
   `test_static_page.py::test_real_app_mounts_page_when_dist_exists` 立刻红（实测 M2：1 failed / 4 passed）。
   页面侧同理：`App.tsx` 是唯一把三个视图接到资料清单上的地方，`SearchView`/`MaterialsView`/`LibraryView` 各自只吃 props。
3. **用例名 vs 断言**：`parses_split_events` 断言的是「两次喂入才拼出一条」+「再喂半个 done 才出第二条」；
   `test_api_routes_win_over_mount` 断言的是 `/api/ping` 仍返回 JSON 且 `/` 仍是页面（两条断言都在，不是只看页面）；
   `confirm_text_counts_blocks` 断言的是三处：份数、知识块数、「原件不在本系统」。没有「名字说 A、断言只测 B」的条目。
4. **注释 vs 事实**：`git grep -n -i datamanager` → 0 命中（`.docs` 除外）；`git grep -n 'deploy/'` → 0 命中；
   **更正（复核轮）**：首轮写这句时 `docker-compose.yml:1` 还有一处「不依赖 dataManager 的任何文件」的注释（审核 F6 抓到），
   已改成「不依赖任何外部平台的文件」，现在 `git grep -n -i datamanager -- ':!.docs'` 才是真的 0 命中。
   新建的 compose 里 `EMBEDDING_PUBLIC_URL` 的注释与实际消费者（MCP 进程）一致；README 里「`/` 是页面、`/meta` 才是元信息」与实测一致（见 2.3）。
5. **静默路径**：入库失败有三种落法但都可见 —— 非 2xx（`ApiError` → 队列里显示服务端原话）、事件流里的 `error`（队列标红）、
   事件流结束却没有结果（显示「事件流结束了但没有结果」）。读资料清单失败 → 表格上方红条 + 重试；检索失败 → 红条 + 服务端原文；
   空库 → 空状态文案（不是错误）；图片块正文是 base64 时不渲染原文，换一句话。
6. **最薄弱的一处**：**上传队列没有取消**。选错文件后只能等它传完（或传完再删）；而且队列只在「资料」页可见，
   在「检索」页点顶部「上传资料」只会跳到资料页（不会直接弹选择框）。这与设计件的入口位置一致，但对「急着换一份文件」的人是卡点。
   下一轮若要改：给队列项加「取消」（`AbortController` 已能从 `uploadFile` 一路传下去，只是没接 UI）。
7. **边界**：见 2.5.1 的越界申报；reach-in 无（前端只经 `api.ts` 说话，后端不动业务代码）；
   重构触发条件未命中（新增的是新模块，不是往一个类里继续堆）；`.docs` 里只多了任务文档、设计件、决策记录，没有截图。

### 2.5.1 越界申报（超出 §1.3 文件所有权）

- **`src/config.py:45`**：`EMBEDDING_ORT_THREADS` 的注释里引用了 dataManager 的 batch-render。**改的是注释一行**，
  原因 R12 要求去掉 dataManager 专用措辞；代价 0（不改变量语义）；已在 2.1 列明。
- **`Dockerfile:55`**：同类措辞（「与 dataManager 的其它子服务一致」）。同上。
- **`tools/arm64_probe/README.md:3,83`**：同上，且第 83 行原本指向已删的 `deploy/README.md`，不改就是断链。
- **`tests/test_static_page.py` 比 §1.5 第 2 步多了一条接线测试**：属于同一单元（静态托管），不是新增单元。
- 其余文件均在 §1.3 清单内。

### 2.6 顺带发现（不在本支修）

- **antd 6 打进单包 1.10 MB（gzip 354 KB）**：对这个体量可以接受，但页面本身只有 ~25 个文件；
  如果以后要压首屏，最有收益的是按视图做 `dynamic import` + `manualChunks` 拆 antd。
- **`tests/test_web_api.py` 单文件跑 6 分 23 秒**：每个测试都走真实 gemma 后端（含图片编码 2–5s）。这是既有设计，不是本次引入；
  合并后主干跑全量会明显变慢，parent 需要有心理预期。
- **模型目录无法用 junction 进 Docker 构建上下文**：BuildKit 不跟随指向上下文外的目录链接，本机验证时只能真拷 518MB。
  已在 2.7 记录临时拷贝的清理。
- **`deploy/` 删除后，dataManager 侧（task/vl-embedding-decouple）不要再引用本仓库的粘贴素材**：那边若有链接指向 `vl-embedding/deploy/`，会 404。

### 2.7 收尾证据

```
# 起过的进程与容器都已收掉
$ Get-CimInstance Win32_Process | Where-Object CommandLine -match 'web.backend.main|mcp_server.py|vite'
（本次核对输出：只剩这条命令自身；两个残留的 python 开发服务已在核对时 Stop-Process 杀掉）

$ docker compose ps
（无输出：api / mcp 均已 down，网络已删）

$ docker images | Select-String 'vl-embedding'
（复核轮已 rmi；清单里只剩 dataManager 任务自己的 data-manager-vl-embedding，与本任务无关）
```

复核轮（G4）收尾：容器与镜像再次收掉（`compose down -v` + `docker rmi`，镜像与卷均无残留）；
本地开发服务与 Chrome 页面未常驻；`models/` 在容器验收后由实体拷贝恢复为 junction。

临时产物（全部在 git 忽略范围内，随 worktree 消失）：

- `.dsh-tmp/vl-embedding-standalone/`：smoke 工程（技术栈验证）、`run/`（本地 qdrant/doc_store/fixture）、`evidence/`（7 张截图 + 看图助手留下的裁图脚本）
- `models/`：本机验证用的目录 junction → 主仓 `models`（`.gitignore` 已排除，不提交）；
  构建镜像时临时拷了 518MB 实体模型，构建完成后已删并恢复 junction。

---
## §3 审查意见（审核者 reviewer-1@2026-11-29T17:47+08:00）

<!-- owner 写标题：`## §3 审查意见（审核者 <标识>）`（T1 写 `## 审查（审核者 <标识>）`）——
     合并提交的 `Review:` 从这里抄，是审核者的会话 id，不是审核提交号。
     审核者写下面各轮，逐条编号，四要素：位置 / repro / 期望 / 实际（+影响）。 -->

### 3.1 第 1 轮（ref `de9869c..46301b6`，2026-11-29T18:05+08:00）

**判定：需修**　P0 × 0 ／ P1 × 4 ／ P2 × 7（P3 观察另列，不作打回理由）

必测项（T3 按 T2 全套）：

| 项 | 结果 | 依据 |
|---|---|---|
| C1 验收对账 | **不过** | AC1–AC4、AC7、AC10、AC11 有钉；AC5/AC8/AC9 的截图钉缺失（F1）；AC6 空态文案零钉（F2） |
| C2 变异抽查 | 通过 | 我另做 M1/M2/M3（非 owner 自报的五条），各自红在预期那条，`git checkout --` 后 `git status --porcelain` 为空 |
| C3 接线 | **半过** | 页面接线 `main.py:148` 有测试，但无 dist 时 skip（F5）；前端视图接线靠截图，无测试（可接受，已记 F1） |
| C4 静默路径 | **不过** | 清单请求失败在检索页 / 库信息页无声（F4）；增强 + 只选过滤恒 400（F11，有文案） |
| C5 话术核对 | **不过** | §2.5「datamanager 0 命中」不成立（F6）；其余核对见下「已核到的声称」 |
| C6 复跑门禁 | 通过 | `pytest tests/test_static_page.py` 5 passed；`-k TestMeta` 4 passed；`tests/test_mcp_proxy.py` 16 passed；`cd web/frontend && npm test` 19 passed；`npm run build` exit 0（tsc 含 `src/**/*.test.ts`） |
| C7 真机 | **不过** | 检索 / 资料 / 容器首页各一张可证；上传 / 删除 / 报错态无图（F1） |
| C8 模块边界 | 通过 | 本仓无层级测试（N/A）；`git grep "fetch(" -- web/frontend/src ':!api.ts'` 空（`api.ts` 确是唯一客户端）；无 `: any`；`mount_frontend` 是唯一新增 Python 公开符号且在 :148 被调用；§1.4「建接口」三处缝与代码一一对应 |
| D1 设计一致 | **不过** | 菜单文字缩进（F3）、详情按钮颜色（F7）、资料卡标题字号（F8）；F9/F10 是已申报偏离，需用户裁定 |

已核到的声称（抽查通过）：`deploy/` 残留 0 命中；`EMBEDDING_PUBLIC_URL` 确实由 MCP 进程（`src/api_client.py:43`）消费，与 compose 注释一致；`/meta` 在 `main.py:96`、挂载调用在 `:148`；`docker compose config` 合法（8001→8001、8103→8103、`/data` 只挂 api）；`constants.ts` 的 100MB 与 10 个扩展名与 `web/backend/config.py:63-68` 逐项一致；README「页面 / `/meta` / 2 个只读工具」与实现一致。

---

F1(P1) `web/frontend/**.tsx` 的真机证据缺失（位置：`.dsh-tmp/vl-embedding-standalone/evidence/`；任务文档 §1.7 AC5/AC8/AC9、§1.8「4 张同视口截图」） | repro: `Get-ChildItem -Recurse .dsh-tmp/vl-embedding-standalone/evidence -Filter after-*.png` → 只有 after-search / after-materials / after-container-page | 期望: after-upload.png、after-delete.png、after-error.png 各在，或 §2 写「未验收 + 原因」 | 实际: 三张都没有，§2 也没写 | 影响: 上传进度、删除确认、服务端报错这三处用户可见行为没有任何真机证据；守它们的只有纯函数单测（`parses_split_events` / `confirm_text_counts_blocks` / `maps_error_message`），接线坏了不会红。

F2(P1) `web/frontend/src/components/ResultList.tsx:53-61`（空结果文案） | repro: `git grep -n "没有找到" -- web/frontend/src` 只命中实现；5 个 `*.test.ts` 无一断言它；截图也无空结果状态 | 期望: AC6「空结果给明确文案」被一条测试或一张截图钉住 | 实际: AC6 的钉（`builds_query_body` + after-search.png）只覆盖「有结果」那一半 | 影响: 空库用户唯一看到的解释文案被改坏或删掉，没有任何门禁能发现。

F3(P1) `web/frontend/src/components/AppShell.tsx:70-76`（Menu 文字缩进） | repro: 两张 1440×900 原图取像素 —— design.png「资料」文字 x=25、「库信息」x=24；after-search.png 同两项 x=37（选中块两侧都是 12..194，盒子一致） | 期望: 标签距选中块左边 12px（variant-b `.menu-item{padding:0 12px}`，item 自 12 起 ⇒ 文字 24） | 实际: 文字 37，即 antd Menu 默认 `itemPaddingInline:24` | 影响: 三条导航标签整体右移 ~13px，与选中块的关系与设计件明显不同；§2.4.1「菜单项 [12,60,183,40] 与设计件逐项相等」只比了盒子、没比文字。

F4(P1) `web/frontend/src/App.tsx:59-70`（`filesError` 只传给 MaterialsView）、`:120-127`、`components/LibraryView.tsx:48-55` | repro: 停掉 api（或让 `GET /api/admin/files` 返回 500）后刷新 `/` —— 检索页无任何提示、侧栏「0 份资料」、库信息页「库还是空的（0 份资料）」；只有资料页有红条 + 重试 | 期望: 三个视图都能看到「读不到资料清单」并给重试 | 实际: 检索页 / 库信息页把「读取失败」渲染成「空库」 | 影响: 用户会以为资料丢了、库是空的——这是最容易被当成数据事故的静默路径，而资料页的红条救不了默认落在检索页的人。

F5(P2) `tests/test_static_page.py:86-97`（`if not FRONTEND_DIST.is_dir(): pytest.skip`） | repro: `Move-Item web/frontend/dist web/frontend/dist.bak; pytest tests/test_static_page.py -q` → **4 passed, 1 skipped**（还原后 5 passed） | 期望: 无论 dist 在不在，删掉 `main.py:148` 都有一条测试红 | 实际: dist 不存在时唯一钉住那一行的接线测试直接跳过，而 `dist` 被 `.gitignore:64` 排除 ⇒ 主干 / CI 的常态正是「不存在」 | 影响: 合并后主干跑全量时这条是 skip 不是 pass；漏掉那行调用只有 AC10 的手工容器验收能兜底。

F6(P2) 任务文档 §2.5 第 4 条 vs `docker-compose.yml:1` | repro: `git grep -n -i datamanager -- ':!.docs'` → 1 命中（`docker-compose.yml:1`「不依赖 dataManager 的任何文件」） | 期望: 0 命中，或 §2.5 写成「只剩 1 处说明性注释」 | 实际: 1 处注释 | 影响: 这条声称被当作 R12「完全移除」的验收口径；不修会让下一次比对误以为已清干净。

F7(P2) `web/frontend/src/components/MaterialsView.tsx:212-214`（`type="link"`） | repro: after-materials.png 取色「详情」文字主色 (44,132,255)≈#1677ff；`.docs/design/vl-embedding-standalone/variant-a.html:168` 是 `.btn.btn-sm.btn-text`（color: var(--text)） | 期望: 深色文字按钮（与 ResultList 的「查看详情」同一处理） | 实际: 蓝色链接 | 影响: 同一个「详情」动作在检索页是深色文字按钮、在资料页是蓝链接；检索页那处正是 owner 按设计件改过的，资料页这处漏了。

F8(P2) `web/frontend/src/components/MaterialsView.tsx:294`（`Typography.Text strong` = 14px） vs variant-a.html:158 的 `.h2{font-size:16px;font-weight:600}` | repro: after-materials.png「资料」字高约 14px | 期望: 16px/600 | 实际: 14px/600 | 影响: 卡片标题层级比设计件弱 2px（细节；可与 F9/F10 一起走裁定或直接修）。

F9(P2·已申报，待用户裁定) `web/frontend/src/components/MaterialsView.tsx:198` 列名「原文长度」 vs variant-a.html:165 `<th>大小</th>` | repro: 对照设计件与 after-materials.png | 期望: 与设计件一致，或用户明确认可改名 | 实际: 已写进 §2.4「已知差异」，理由成立（`content_length` 是 Markdown 字符数不是文件字节），但**没有任何用户话** | 影响: 用户看到的是设计件之外的列名；按技能「偏离由用户裁定」，§5 必须有一句裁定，否则结算时按未申报偏离处理。

F10(P2·已申报，待用户裁定) `web/frontend/src/components/SearchView.tsx:111-130` | repro: design.png 两个下拉右侧是实心三角（variant-b `.select::after` border-top），after-search.png 是 antd chevron | 期望: 与设计件一致，或用户裁定 | 实际: 保留 chevron（§2.4 理由：覆写图标与 R1「控件用 antd」冲突） | 影响: 控件细节与设计件不同；同 F9，需要用户一句话。

F11(P2) `web/frontend/src/components/SearchView.tsx:64-67` + `api.ts:203-218` + `web/backend/routers/user.py:75-79` | repro: 清空输入框 → 只选「块类型」→ 保持「检索增强」开（默认开）→ `POST /api/user/query` 返回 400「检索增强需要提供 text 或 image_base64」 | 期望: 只选过滤时自动按元数据模式（`enhanced=false`）走，或像「空文本」那样先拦一句 | 实际: 把服务端 400 原话当报错弹出 | 影响: 页面上两个过滤控件 + 默认开启的增强开关组合成一个必然失败的检索；`buildQueryBody` 的注释把「只按条件浏览」当成支持的路径，但默认状态下走不通。

P3（不作打回理由）：

1. README.md:152「上传（SSE 逐条进度）」：后端只发 2 条事件（`admin.py:76-98`），前端把 processing clamp 到 5–95%，进度条实际从 5% 直接跳 100%。
2. 空库时侧栏只有「0 份资料」，没有「0 个知识块 / 0 维」（`format.ts:82-91`）；LibraryView 有解释文案，可接受。
3. 本机 `python mcp_server.py` 默认 8101（README:175/:178）vs 容器 8103（:197）；R13 的宿主端口由 compose 满足，两处并列别混读。
4. §2.3 的 js 产物 1,100.98 kB 与复跑 1,100.42 kB 差 0.56 kB（文件名一致，结论不变）。
5. AC10 的 docker 复跑我没做：本机已无 `vl-embedding` 镜像（只剩 `data-manager-vl-embedding:latest`），重建要把 518MB 模型拷进构建上下文；Dockerfile 三分段、`COPY --from=frontend /app/web/frontend/dist` 与 `FRONTEND_DIST` 路径、curl 在 runtime 阶段、`docker compose config` 都对得上，但「容器里 `/` 返回页面」这一条我按 owner 的 §2.3 记录与 after-container-page.png 采信，未复跑。

### 3.2 第 2 轮（ref `46301b6..f4abdb7`，2026-11-29T18:26+08:00）

**判定：可合并**　P0 × 0 ／ P1 × 0 ／ P2 × 0（两条设计偏离待用户裁定，见文末；另 5 条 P3 不打回）

只重看受影响项，不重读全文：

| # | 结论 | 我实测到的 |
|---|---|---|
| F1 | 已修 | `evidence/` 下 `after-upload.png`（processing 5% + 队列）、`after-delete.png`（确认框「13 个知识块…原件不在本系统…」）、`after-error.png`（broken.docx 红条 + 服务端原话 `File is not a zip file`）三张都在，且与 after-search / materials / container 的数据自洽（manual.md 3 块 + progress-sample.md 13 块 = 侧栏 16 块）；AC5 的「done 后列表出现该文件与块数」在同批图的 after-delete / after-error 里可见（队列「已入库 13 个知识块」+ 表格 13） |
| F2 | 已修 | `format.ts::resultEmptyText` + `format.test.ts::empty_result_copy`；`ResultList` 改用它，渲染路径没有第二份文案 |
| F3 | 已修 | 重新取像素：after-search.png「资料」文字 x=25、「库信息」x=25（design 25/24），选中块仍 12..194；实现是 `<Menu inlineIndent={12}>` |
| F4 | 已修 | `after-list-error.png`：顶部红条「读不到资料清单」+ 重试 + 侧栏「读不到资料清单」（不再是「0 份资料」），落在检索页；`LibraryView` 收 `unavailable`；`siderStats` 有测试 |
| F5 | 已修 | 有 dist：7 passed；**移走 dist：7 passed（无 skip）**；把 `create_app` 里的 `mount_frontend` 注释掉 → 2 failed（`test_create_app_mounts_page`、`test_router_order_meta_before_mount`），`git checkout --` 后 `git status --porcelain` 空 |
| F6 | 已修 | `git grep -n -i datamanager -- ':!.docs'` → 0 命中（exit 1）；§2.5 已附更正 |
| F7 | 已修 | 新 after-materials.png「详情」文字取色 (52,56,52) ≈ rgba(0,0,0,.88)，不再有蓝色分量 |
| F8 | 已修 | 「资料」标题墨迹高 15px（16px 字号），代码 `fontSize: 16` |
| F9 | 待裁定 | 见下「待裁定」 |
| F10 | 待裁定 | 见下「待裁定」 |
| F11 | 已修 | `api.ts::effectiveEnhanced` + `api.test.ts::filters_only_uses_single_stage`：只选过滤 → `enhanced=false`，过滤字段保留 |

本轮复跑：`pytest tests/test_static_page.py` 7 passed（有 / 无 dist 各一次）、`-k TestMeta` 4 passed、
`npm test` 22 passed（19 + 3）、`npm run build` exit 0。真实 `app` 冒烟（重构后默认挂载）：`/` → 200 `text/html`、
`/meta` → 200、`/health` → 200、未知路径 → 404。

**待裁定（不计 P 级，但合并前置）**

- D-1 资料表列名「原文长度」vs 设计件「大小」。
- D-2 筛选下拉箭头 chevron vs 实心三角。

两条已按 §4.2 升级给 parent 转达，实现侧不再有可做动作；**合并前必须有用户一句话**，否则 §5 按「未批准偏离」记。
用户若选「照设计件」，回改是 2 行（列名 + 覆写 Select 箭头），不需要重审。

**新发现（全 P3，不打回）**

1. §5 的模板行被删了：现在只剩「闸口记录」、没有交接块，`裁定 / 合并 / 合并后门禁 / 清理 / 遗留` 五行也没了
   （`git diff 46301b6..HEAD -- .docs/tasks/vl-embedding-standalone.md` 里能看到删除）。§5 是 parent 的段落，填之前把它补回。
2. §2.7 两处过期：:459 仍列 `vl-embedding latest standalone-check` 镜像存在，:462 又说镜像已 `docker rmi`；:467 仍写 `evidence/（三张截图）`，而 §2.4 现在列了 7 张。
3. §2.3.1 的容器复跑写成 `/assets/*.js 200（1,100,xxx B）`——占位符不是实测值。若它要当 AC10 的最终证据，请贴真实数字（这条同时回答第 1 轮 P3-5 我没能复跑那一条）。
4. AC8 的「删完列表刷新」仍无钉：`after-delete.png` 是确认框（删除前），没有删除后的列表；代码里 `onReload()` 在（`MaterialsView.tsx:180`），行为对，故只记 P3。
5. AC9 的截图走的是「入库处理失败」，不是它字面上的「不支持类型 / 空库 404」；机制是同一条（`ApiError.detail` → 红条 / 队列），验收上可以，但要对得上字面就得再补一张空库查询 404。

---

## §4 修复记录

### 4.1 第 1 轮回应（对应 §3.1 的 F1–F11）

| F | 改了什么 | 钉住它的测试 | 变异证据 |
|---|---|---|---|
| F1(P1) | 补三张真机截图：`after-upload.png`（入库队列 processing→done）、`after-delete.png`（确认框写明 13 个知识块）、`after-error.png`（坏 docx → 队列显示服务端原话 `File is not a zip file`）；路径写进 §2.4 | 截图 + 其背后的纯函数测试（SSE 解析 / 删除文案 / 错误映射） | 不适用（证据类修复） |
| F2(P1) | 空结果文案抽成 `format.ts::resultEmptyText(total)`，`ResultList` 用它渲染空态 | `format.test.ts::empty_result_copy`（断言两个动作都在） | 把返回值改成 `''` → 该条红 |
| F3(P1) | 根因不是 token 而是 antd 给 inline 菜单项加的**内联** `padding-left`：改用 `<Menu inlineIndent={12}>`；先试过 `itemPaddingInline` token 与 CSS 覆写（都被内联样式压过，已撤掉） | 视觉复核：菜单文字 x=24（设计件 24/25），选中块仍 12..194 | 实测 `inline="padding-left: 12px; textLeft=24"` |
| F4(P1) | `filesError` 提到 `App`：全局红条 + 「重试」（三视图共用，`MaterialsView` 的重复红条删掉）；侧栏改走 `format.ts::siderStats(unavailable,…)`，失败时显示「读不到资料清单」而不是「0 份资料」；`LibraryView` 收 `unavailable`，失败时不再说「库还是空的」 | `format.test.ts::sider_marks_unavailable` + 截图 `after-list-error.png`（检索页：红条 + 侧栏 + 重试） | `siderStats` 忽略 `unavailable` → 该条红 |
| F5(P2) | `main.py` 拆出 `create_app(dist_dir)`（页面挂载在函数里，`/meta` 等放进 `meta_router`）；接线测试改成「用临时目录构造 app」 | `test_static_page.py::test_create_app_mounts_page`、`::test_create_app_without_dist_serves_no_page`、`::test_router_order_meta_before_mount` | 把 dist 移走 → **7 passed（不再 skip）**；把 `create_app` 里的 `mount_frontend` 去掉 → 2 条红 |
| F6(P2) | `docker-compose.yml:1` 注释改「不依赖任何外部平台的文件」；§2.5 第 4 条追加更正 | `git grep -n -i datamanager -- ':!.docs'` → 空 | 不适用（文档声称） |
| F7(P2) | 资料表「详情」由 `type="link"` 改 `type="text"` | 截图取色：`rgba(0,0,0,0.88)`（设计件 `var(--text)`） | 不适用 |
| F8(P2) | 资料卡标题 16px/600 | 截图 + 实测 `style.fontSize = 16px` | 不适用 |
| F9(P2) | 保留「原文长度」列名；理由不变，**待用户裁定**（本轮已报文请 parent 转达） | — | 不适用 |
| F10(P2) | 保留 antd chevron 箭头；**待用户裁定**（同上） | — | 不适用 |
| F11(P2) | 新增 `api.ts::effectiveEnhanced(text, enhanced)`：没有查询文本时强制单阶段，`buildQueryBody` 用它 | `api.test.ts::filters_only_uses_single_stage`（只选过滤 → `enhanced=false` 且过滤字段保留） | 让 `effectiveEnhanced` 直接返回 `enhanced` → 该条红 |
| P3-1 | README 页面表里「SSE 逐条进度」改成「SSE 两条事件：processing → done/error，进度条据此显示阶段」 | — | 不适用 |

复跑与容器证据见 §2.3.1；截图清单见 §2.4（复核轮补到 10 张）。

### 4.3 第 2 轮 P3 的随手修（审核不打回，但都做了）

- **P3-1 §5 骨架**：被误删的「裁定 / 合并 / 合并后门禁 / 清理 / 遗留」与交接块已按 `templates/task-doc.md` 补回（见 §5 末的更正行）。
- **P3-2 §2.7 过期两处**：镜像行改成「已 rmi，只剩 dataManager 任务自己的镜像」；`evidence/` 从「三张截图」改成「10 张截图」。
- **P3-3 §2.3.1 占位符**：改成实测 `/assets/index-CySB6AZD.js` **1,100,813 B**（这正是第 1 轮 P3-5「审核无法复跑容器」的答案：owner 复跑过，数字是量的）。
- **P3-4 AC8「删完列表刷新」**：补 `after-delete-refresh.png`——删除确认后 toast 显示「已删除，移除了 1 个知识块」，表格与侧栏同时刷新（2 份 / 4 个知识块）。
- **P3-5 AC9 字面用例**：补 `after-unsupported.png`（`.txt` 被客户端预检拦下，提示支持的类型）。
  同时发现一处口径差异：**删光资料并不等于「空库 404」**——集合还在，检索返回 0 条并显示空结果文案（`after-empty-search.png`，正好也是 AC6 的现场）。
  「空库 404」只在集合从未创建时出现（后端 `routers/user.py:57`），页面把 404 收敛成空库；这个行为比 404 更合理，不改。

### 4.2 待用户裁定（本轮新增，尚无人话）

- **F9** 资料表列名「原文长度」vs 设计件「大小」：`content_length` 是解析出的 Markdown 字符数，不是上传文件字节数，照抄「大小」会让用户误读体积。
- **F10** 筛选下拉的箭头：设计件是实心三角，实现保留 antd chevron（覆写图标与「控件用 antd」冲突）。

两条都在 §2.4「已知差异」里有理由；**用户已裁定**：2026-11-29T18:31 原话「行」＝按现状保留（经 parent 转达，记入 §5）。

## §5 收尾

<!-- parent 写。 -->

- 闸口记录：G1 用户批准（2026-11-29T17:12「行，按你的推荐」）→ G2 编码 → G3 两轮审核，第 2 轮判**可合并**
- 裁定：用户原话「行」（2026-11-29T18:31，经 parent 转达）——两条设计偏离**按现状保留**：
  ① 资料表列名保留「原文长度」（`content_length` 是解析后 Markdown 字符数，不是文件体积）；
  ② 筛选下拉保留 antd 自带 chevron（不覆写组件图标）。
  越界申报（见 §2.5.1，均为一行注释级）：`src/config.py` / `Dockerfile` / `tools/arm64_probe/README.md`。
- 合并：`9ca6665`（`--no-ff` 到 `main`），`Review: reviewer-1@2026-11-29T17:47+08:00`
- 合并后门禁（主干实测）：`uv run python -m pytest` **219 passed**；`web/frontend` 干净 `npm ci` 后 `vitest` **22 passed**、`npm run build` exit 0（dist 1,100.81 kB）。
- 清理：worktree `F:\programing\vlEmbedding_wt\vl-embedding-standalone` 与分支 `task/vl-embedding-standalone` 已删；`git worktree list` 仅剩 `F:/programing/vlEmbedding  9ca6665 [main]`。
- 遗留：上传队列无「取消」（选错文件只能等传完再删；`uploadFile` 已支持 signal，下轮接 `AbortController`）。

### 交接块（parent 换人/上下文耗尽时接这五行）

```
停在：<G2 第 3 步 / G3 待复审>
已批：<设计锁 hash 与批准时间>
未做：<下一步动作，一条命令>
勿动：<本任务禁区>
文档：.docs/tasks/vl-embedding-standalone.md §0–§5
```

> 更正（复核轮）：以上 §5 骨架曾被 owner 在拼接 §2/§4 时误删，现按 `templates/task-doc.md` 原样补回（审核 P3-1）。