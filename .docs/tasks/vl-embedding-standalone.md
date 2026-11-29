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
`:8001` 的 HTTP API 与 `:8101` 的 MCP 端点可被外部直接调用，`docker compose up` 一条命令把两者起起来。

### 1.1 需求（每条带来源）

- R1 服务根地址打开就是界面；控件用 ant design（按钮 / 表格 / 输入 / 进度 / 抽屉都用 antd 组件，不手搓样式库）。 [→ 用户原话 2026-11-29T16:18]
- R2 只做「简单页面」：一屏内完成检索与资料管理，不引入登录、权限、多页面路由。 [→ 用户原话 2026-11-29T16:18]
- R3 入库与删除能在页面上完成（否则页面离不开 dataManager 的界面）。 [→ 用户原话 2026-11-29T16:18]
- R4 仓库根一条命令把 api 与 mcp 起成容器，不依赖 dataManager 的编排 / nginx / 网关。 [→ 用户原话 2026-11-29T16:18]
- R5 HTTP 端口对外可达，外部程序能直接调本项目的 REST。 [→ 用户原话 2026-11-29T16:18]
- R6 MCP 端口对外可达，MCP 客户端能直接连本项目，不经 dataManager 的 mcp-server 挂载。 [→ 用户原话 2026-11-29T16:18]
- R7 仓库内不再保留「必须接进 dataManager 才能用」的前置（图片出口、端口、MCP 形态都由本项目自己承担）。 [→ 用户原话 2026-11-29T16:18]

外观：待批

样张（未批，供挑选布局）：`.docs/design/vl-embedding-standalone/variant-a.html`（单栏一页到底）、`:variant-b.html`（左侧导航）、`:variant-c.html`（顶部标签页）。
视口 1440x900；只画「标题 + 检索 + 结果 + 资料表格」这一屏，不覆盖上传进度、删除确认框、详情抽屉。

### 1.1b 待用户裁定（不进执行范围）

以下五条都是我的建议，用户回话后才改写成「用户原话」并移进 1.1：

- **Q1 布局**：A 单栏 / B 左侧导航 / C 顶部标签页，挑一个（打开上面三份样张即可判断）。
- **Q2 页面功能清单**：检索（文本 + 块类型/资料过滤 + 检索增强开关）、结果列表（分数 / 面包屑 / 正文 / 图片缩略 / 查看详情）、
  资料表格（详情 / 删除）、上传（SSE 进度）、库信息条（资料数 / 知识块数 / 维度）。
- **Q3 首页归属**：`/` 给页面，原 JSON 元信息移到 `/meta`（现在 `/` 返回 JSON，见 1.2 第 3 条）。
- **Q4 MCP 工具面**：保持 2 个只读工具（query / get_collection_info），还是恢复 add_file + delete_file。
- **Q5 本仓库 dataManager 专用材料**：`deploy/`、`tools/datamanager_relay_check.py`、`tools/mcp_shell_probe/` 随本次删除。

### 1.2 事实核对

> 本仓库无 `.docs/subagent-overlay.md`，按技能缺省执行（无 overlay）；门禁 = `uv run python -m pytest` + `npm run build` + `npm run test`。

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

**文件所有权（第二期，Q5/Q4 裁定后才执行）**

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
| **建接口（编排）** | 本项目第一次有自己的部署入口 | 新文件根 `docker-compose.yml`：services api / mcp，端口 8001 / 8101 对外，`/data` 卷归 api |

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

| 文件:行 | 为什么 |
|---|---|

### 2.2 新增/修改的测试及其守住的行为

| 测试 | 守住什么 | 变异证据（改坏后红在哪条） |
|---|---|---|

### 2.3 门禁输出

```
$ <命令>
<最后一行>
exit <code>
```

### 2.4 设计一致性（有设计稿时）

<!-- 这张表来自 §五 的看图助手（≤10 行那张）；图片不进 owner 上下文。
     不一致的项自己先修，修完重拍受影响的状态、再问一次。不拼并排图。 -->

| 项 | 设计件 | 实现 | 状态 |
|---|---|---|---|

截图（各自一张，供审核者分别看）：
- 设计件渲染：`<worktree>/.dsh-tmp/vl-embedding-standalone/evidence/design.png`
- 实现：`<worktree>/.dsh-tmp/vl-embedding-standalone/evidence/after-<state>.png`

### 2.5 自审（T2/T3 七条；T1 只做 1/4/5）

> 级别：<T1 / T2 / T3>　跳过：<I0、规划批准、C3–C6…，附理由；外观批准不在可跳项里>

1. 变异：<变异 / 期望红 / 实际红在哪条>
2. 接线：<哪一行，删掉哪条测试红>
3. 用例名 vs 断言：<…>
4. 注释 vs 事实：<grep 了什么>
5. 静默路径：<失败时用户看到什么>
6. 最薄弱的一处：<如实写>
7. 边界：<reach-in / 重构触发 / 格式三件 / 越界申报>

### 2.6 顺带发现（不在本支修）

- <…>

### 2.7 收尾证据

```
# POSIX
$ ps -eo pid,ppid,args | grep -E '<测试/构建/浏览器进程名>'
# PowerShell
$ Get-CimInstance Win32_Process | Where-Object CommandLine -match '<同上>'
<输出：应只有这条命令自己>
```

---

## §3 审查意见

<!-- owner 写标题：`## §3 审查意见（审核者 <标识>）`（T1 写 `## 审查（审核者 <标识>）`）——
     合并提交的 `Review:` 从这里抄，是审核者的会话 id，不是审核提交号。
     审核者写下面各轮，逐条编号，四要素：位置 / repro / 期望 / 实际（+影响）。 -->

### 3.1 第 1 轮

```
F1(P0) <file:line> | repro: <命令/测试> | 期望: <…> | 实际: <…> | 影响: <用户会怎样>
```

没有 finding 就写「无」。判定：<可合并 / 需修>（不要预填一个结论；预填的 finding 和结论会被当成真的读）

---

## §4 修复记录

<!-- owner 写。对每条 finding 的回应。 -->

| F | 改了什么 | 钉住它的测试 | 变异证据 |
|---|---|---|---|

---

## §5 收尾

<!-- parent 写。 -->

- 闸口记录：<G1 通过 … G3 第 n 轮可合并>
- 裁定：<偏离申报 / 越界 / 无>
- 合并：`<commit>`，`Review: <审核者标识，从 §3 标题抄：优先会话 id，否则 名字@时间>`
- 合并后门禁：<绿 / 红 + 处置>
- 清理：<worktree / 分支 已删，附 list 输出>
- 遗留：<进队列的编号 + 去向>

### 交接块（parent 换人/上下文耗尽时接这五行）

```
停在：<G2 第 3 步 / G3 待复审>
已批：<设计锁 hash 与批准时间>
未做：<下一步动作，一条命令>
勿动：<本任务禁区>
文档：.docs/tasks/vl-embedding-standalone.md §0–§5
```