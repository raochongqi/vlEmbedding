# vlEmbedding 独立化：页面 / MCP / 容器怎么做

## 结论

1. **MCP 与 HTTP 端口已经是「自己的」**：`mcp_server.py` 能独立起 streamable-http（默认 8101，容器 8103），
   工具面是 `query` / `get_collection_info`；REST 在 `web/backend`（默认 8001）。缺的不是端口，而是
   ①对外发布端口的编排、②一个人侧界面。
2. **页面管道已经预留好，只是没有产物**：`web/backend/main.py:120-122` 在 `web/frontend/dist` 存在时把它挂到 `/`；
   `.gitignore:63-65` 已忽略 `web/frontend/{node_modules,dist,.vite}`；README 写着「未移植」。所以这次是**补上产物**，
   不是新建一条托管通道。
3. **前端形态选 Vite + React 19 + antd 6（纯静态产物）**。实测（`.dsh-tmp/vl-embedding-standalone/smoke`）：
   `npm install` 134 包 2 分钟、`vite build` 6.75s、dist 897 KB（gzip 289 KB）。不引入 Next.js ——
   antd 是 React 组件库，静态产物由 FastAPI 托管即可，多一个 Node 运行时没有任何收益。
4. **容器侧缺的是「根编排」**：`deploy/` 里的 compose 片段是写给 dataManager 抄的（`deploy/docker-compose.fragment.yml:1`），
   仓库根没有自己的 `docker-compose.yml`，所以现在无法「本仓库一条命令起来」。

## 证据

| # | 结论 | 等级 | 证据 |
|---|---|---|---|
| 1 | 静态托管已存在，无产物 | 实测 | `web/backend/main.py:120-122`；`git ls-files` 里没有 `web/frontend/` |
| 2 | 根路由 `/` 现在返回 JSON，占用着页面位置 | 实测 | `web/backend/main.py:94`；`tests/test_web_api.py:109` 断言该 JSON |
| 3 | REST 端点足以支撑「检索 + 资料 + 上传 + 删除」 | 实测 | `web/backend/routers/admin.py:51,113,150,185,218,231`、`routers/user.py:37,174,205,237` |
| 4 | 图片 URI 由服务端返回**相对**路径，绝对化由客户端做 | 实测 | `web/backend/routers/user.py:33`；`src/mcp_server.py:273` |
| 5 | MCP 可独立起、2 个只读工具；`delete_file`/`add_file` 的注册被注释掉，理由是挂在 dataManager 只读面后面 | 实测 | `src/mcp_server.py:68,156,295,330,338`；`test_mcp_server.py:47` |
| 6 | 镜像只有 Python 两阶段，前端没有构建阶段 | 实测 | `Dockerfile:32,50,79-81`；`EXPOSE 8001 8103`（`Dockerfile:107`） |
| 7 | 自带编排缺失 | 实测 | `deploy/docker-compose.fragment.yml:1`（「抄进 dataManager/docker-compose.yml」）；根目录无 `docker-compose.yml` |
| 8 | antd 6 + vite 7 + react 19 在本机可装可构建 | 实测 | 见「结论」3 的 smoke 构建输出 |
| 9 | 页面同源访问不需要 CORS | 推理 | `web/backend/config.py:60` 只放 localhost:5173/3000；同源请求不经过 CORS 预检 |

## 方案对比

### 前端形态

| 方案 | 做法 | 代价 | 风险 | 推荐度 |
|---|---|---|---|---|
| **A 静态 SPA（Vite+React+antd）** | 构建到 `web/frontend/dist`，FastAPI 同源托管 | 新增一个 node 构建阶段（Docker 构建 +1~2 分钟）、package-lock 进 git | 需要 node 镜像；镜像体积增加（构建阶段不进最终镜像） | ★★★ |
| B 单 HTML + antd UMD（CDN） | 无构建、无 npm | 离线/内网容器里 CDN 不可用，必须把 UMD 包 vendored 进 git | 依赖手工维护版本；组件能力受限 | ★★ |
| C 搬到 dataManager 的 Next.js 页面 | 复用 `frontend/domains/knowledge` | 需要 Next.js 运行时 + ag-grid/TanStack Query/zod 一整套 | 与「独立、简单页面」直接冲突；跨仓库复制 | ★ |

### 首页归属

| 方案 | 做法 | 代价 |
|---|---|---|
| **`/` 给页面，JSON 移 `/meta`**（推荐） | 改根路由 + 一处测试 | 打破 `/` 的 JSON（唯一已知消费者是测试） |
| 页面挂 `/ui/`，`/` 保留 JSON | 不动现有行为 | 用户要记住一个路径；「可访问页面」变成二等入口 |
| 两者都留（内容协商） | 按 Accept 分流 | 两条行为的组合没人测得起；排障时先要问「你怎么打开的」 |

### MCP 工具面

| 方案 | 做法 | 代价 | 风险 |
|---|---|---|---|
| **保持 2 个只读工具**（推荐） | 不动代码，只改注释与文档 | 无 | agent 不能自助入库/删除（本来也没验过可靠性） |
| 恢复 `add_file` + `delete_file` | 取消两处注释 | 改 3 处测试断言 | 写工具的可靠性未验证；误删风险从「人点」变成「模型调」 |

## 未解决的问题

- 页面功能细项（详情抽屉、以图搜图、批量删除、库信息）由用户定；样张只画了「检索 + 资料」主屏。
- 本仓库内的 dataManager 专用材料（`deploy/`、`tools/datamanager_relay_check.py`、`tools/mcp_shell_probe/`）
  是否随本次删除，需用户裁定。
