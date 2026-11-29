# MCP「套壳」探针：把我们的 MCP 挂到别人家的 FastMCP 父服务后面

回答一个具体问题：**这样挂载之后，客户端看到的是"一组工具"还是"多组"？**（以及挂载本身的三个风险点。）

```powershell
# 用本仓库的 torch-free 验证环境（它带官方 mcp 客户端）
.\.venv-gemma\Scripts\python.exe tools\mcp_shell_probe\run.py
```

跑一次约 2 分钟（首次会下载 `fastmcp-slim`，之后走缓存）。成功时退出码 0。

## 三个文件

| 文件 | 角色 |
| --- | --- |
| `parent.py` | 模仿 dataManager 的 `mcp-server`：一个本机工具 `list_tables` + `mount(create_proxy(子服务), namespace="kb")`。只用 `fastmcp`，不碰他们的仓库 |
| `fake_rest.py` | 最小的假 REST（stdlib `http.server`），只实现链路用到的 `/api/user/query` 与 `/api/user/collections/{name}` |
| `run.py` | 编排：起假 REST → 起**我们真实的 MCP 服务**（`mcp_server.py`）→ 起父服务 → 用官方 mcp 客户端拉 `tools/list`、调工具、断言 |

父服务进程用 `uv run --no-project --python 3.12 --with "fastmcp-slim[server]==4.0.11"` 拉起
——**钉的是 dataManager `mcp-server` 那个版本**，且 `--no-project` 保证不读本仓库的
`pyproject.toml`、不碰他们的仓库。

## 它断言什么（12 条）

| 断言 | 说明 |
| --- | --- |
| 我们的 MCP 起得来 | 先决条件 |
| 父服务（fastmcp 4.0.11）起得来、`/health` 通 | 挂载没把父服务搞崩 |
| **客户端只看到一份 `tools/list`** | 1 个本机 + N 个挂载，共 N+1；这就是"不会变成多组"的证据 |
| 挂载来的工具全部带 `kb_` 前缀 | `namespace="kb"` 生效 |
| 本机工具 `list_tables` 没被加前缀 | 命名空间不外溢 |
| `kb_query` 取回 REST 的真实结果 | 父 → 代理 → 我们 → REST 整条链路通 |
| **绝对图片 URL 原样穿过代理** | 图片走纯文本 URL 这条通道在套壳后依然成立 |
| `kb_get_collection_info` 也通 | 第二个工具同样可用 |
| **后端不可达时父服务仍能启动** | 符合 dataManager"启动期不探测后端"的立场；否则我们的容器会拖垮他们的工具服务器 |
| 子服务离线时父服务自己的工具照常可用 | 故障不扩散 |
| 子服务补起后 `kb_*` 自动出现（不重启父服务） | 代理是动态的，能自愈 |

最近一次（撤下 `delete_file` 之后）实测：**12/12 通过**，`tools/list` 实际内容为
`list_tables` + `kb_query` + `kb_get_collection_info`。

## 两个坑

* **Windows 控制台是 GBK**：脚本内部统一 UTF-8，但把中文打到 GBK 控制台会花屏。要看清就
  `chcp 65001`，或把输出重定向到文件再读。
* **跨实现互操作是本探针的重点之一**：父服务是 Prefect 的 `fastmcp` 4.0.11，我们这边是
  **官方 `mcp` SDK 的 `FastMCP`**（`stateless_http=True`）。两者协议上能对上，但换他们父服务
  的版本（或换我们的 `mcp` 版本）都该重跑一遍。

## 它**证明不了**什么

* OWUI 界面里怎么展示（几张卡片、工具名带不带 `<server_id>_` 前缀）——那是 OWUI 自己的事，
  协议层看不出来。已知的一条：OWUI 的**授权粒度挂在"连接"上**，所以套壳之后知识库与数据表
  共用一个 `access_grants`（要分开就得取消挂载）。
* 真机 ARM 上的性能与行为（见 `tools/arm64_probe/`）。
* 生产规模下的并发（本地探针是单请求串行）。
