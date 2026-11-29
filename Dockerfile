# syntax=docker/dockerfile:1.7
#
# vlEmbedding 服务镜像（**单镜像、双进程**）：EmbeddingGemma 2 / ONNX int8 / 纯 CPU。
#
# 一个镜像两种跑法（compose 里两个服务只差 command 与 environment）：
#   api   python -m web.backend.main                    存储的唯一所有者（REST + Qdrant + doc_store + 模型，:8001）
#   mcp   python mcp_server.py --mode streamable-http   MCP 端点（纯 HTTP 代理，:8103）
#
# 为什么合成一个镜像：模型现在跟着源码树走（models/ 预置在磁盘上，构建期不联网），
# 而两个镜像的 venv 层本来就是同一批层 —— 分成两个目标只剩"多构建一次、多一个 tag"。
# 真正防止 MCP 碰存储的是**它不挂数据卷**（compose 里它没有 vl_embedding_data），
# 而不是镜像里有没有模型文件。
#
# 三个阶段：前端（node）→ Python 依赖（uv）→ 运行时。
# 前端产物在运行时阶段被拷进 web/frontend/dist，FastAPI 同源托管到 "/"。

# 构建:
#   docker build -t vl-embedding .
# 前置：models/gemmaEmbedding/ 必须已存在（怎么来见 README「模型」一节）。
#
# 平台：linux/amd64 与 linux/arm64 都可构建。部署目标是**老 ARM（低于 ARMv8.2-A）**，
# 已用 QEMU 模拟 cortex-a53/a72 实测 onnxruntime 1.24.4 能 import 并完成真实 int8 推理，
# 复现步骤见 tools/arm64_probe/README.md。
#
# 镜像里为什么没有 torch：EmbeddingGemma 2 走 ONNX 运行时，不需要 torch；
# AutoImageProcessor 会强制要求 torch，改用 Gemma4ImageProcessorPil 绕开
# （两者输出的最终嵌入余弦 0.99999993）。
#
# 内网/离线部署：在有网机器上构建好再搬运镜像
#   docker save vl-embedding | gzip > vl-embedding.tar.gz

# ─────────────────────────────────────────────────────────────────────────────
# 阶段 0：前端构建（node）——产出 web/frontend/dist
# ─────────────────────────────────────────────────────────────────────────────
# 只把 package*.json 先拷进来：改页面代码不会让 npm ci 这一层失效。
# registry 用内网镜像，与上面 apt/PyPI 走镜像的做法一致（离线/内网机器也能构建）。
FROM node:22-slim AS frontend

ARG NPM_REGISTRY=https://registry.npmmirror.com
ENV NPM_CONFIG_REGISTRY=${NPM_REGISTRY}

WORKDIR /app/web/frontend

COPY web/frontend/package.json web/frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund

COPY web/frontend/ ./
RUN npm run build

# ─────────────────────────────────────────────────────────────────────────────
# 阶段 1：Python 依赖（uv + uv.lock，--frozen 保证可复现）
# ─────────────────────────────────────────────────────────────────────────────
FROM python:3.12-slim-bookworm AS builder

# 国内网络/内网构建：apt 走 USTC、PyPI 走清华、npm 走 npmmirror
ENV UV_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple
ENV UV_EXTRA_INDEX_URL=https://pypi.org/simple
ENV UV_PROJECT_ENVIRONMENT=/app/.venv

COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

WORKDIR /app

# 先只装依赖：改代码不会让这一层失效
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

# ─────────────────────────────────────────────────────────────────────────────
# 阶段 2：运行时（模型 + 源码都在这里）
# ─────────────────────────────────────────────────────────────────────────────
FROM python:3.12-slim-bookworm AS runtime

RUN sed -i 's|deb.debian.org|mirrors.ustc.edu.cn|g' /etc/apt/sources.list.d/debian.sources \
 && apt-get update && apt-get install -y --no-install-recommends curl \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY --from=builder /app/.venv /app/.venv

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONFAULTHANDLER=1 \
    EMBEDDING_BACKEND=gemma

# ── 模型：从源码树 COPY ──────────────────────────────────────────────────────
# models/ **不进 git**（0.5GB 会让每次 clone 都拖着它），按部署资产放磁盘上；
# 预置与刷新见 README「模型」一节（tools/fetch_model.py，带了 8 个必需文件的白名单
# —— 上游还有 fp32/q4/audio 等变体，全量 6.1GB）。
# 放在源码之前：改代码不会重拷这 518MB。
COPY models/gemmaEmbedding/ /model/
COPY tools/fetch_model.py /tmp/fetch_model.py
# 构建期就把"模型是否齐全"钉死，别等容器起来才发现
RUN python /tmp/fetch_model.py --check-only --out /model && rm -f /tmp/fetch_model.py

# ── 源码：显式列举 ───────────────────────────────────────────────────────────
# 刻意不用 `COPY . .`：构建上下文里有 0.5GB 的 models/，那会把模型再复制一份进镜像。
# 新增顶层目录/文件时要同步这里（tests/、docs/、tools/ 运行期用不到，不进镜像）。
COPY src/ ./src/
COPY web/ ./web/
# 前端产物：由阶段 0 构建，放在 `web/backend/main.py` 期待的路径上（同源托管到 "/"）
COPY --from=frontend /app/web/frontend/dist ./web/frontend/dist
COPY cli.py mcp_server.py pyproject.toml uv.lock README.md ./

# ── 默认按 api 跑（MCP 服务由 compose 覆盖 command 与健康检查）────────────────
ENV EMBEDDING_MODEL_PATH=/model \
    EMBEDDING_QDRANT_PATH=/data/qdrant \
    EMBEDDING_DOC_STORE_PATH=/data/doc_store.db \
    EMBEDDING_API_HOST=0.0.0.0 \
    EMBEDDING_API_PORT=8001 \
    EMBEDDING_TRUNCATE_DIM=512 \
    EMBEDDING_MCP_NAME=vl-embedding \
    EMBEDDING_MCP_HOST=0.0.0.0 \
    EMBEDDING_MCP_PORT=8103
# MCP 那三个变量对 api 进程无副作用，写在这里是为了让 EXPOSE 8001 8103、健康检查与
# 实际监听端口自洽（src 里的默认端口是 8101 —— 那是"本机开发时 8103 可能被占"的历史值，
# 容器里必须是 8103）。
# 剩下必须由 compose 给的只有连接类变量：EMBEDDING_API_URL（MCP 连 REST）与
# EMBEDDING_PUBLIC_URL（拼给人点开的图片绝对 URL）。

# 注意：这里**不**设线程上限。镜像是通用件，真机原生执行时应当在多核上跑满；
# 而 QEMU 模拟下线程池会被放大到 1600%+ CPU（实测），那属于部署环境的取舍 ——
# 见 README 的线程一节。需要单独限制 ONNX 时用 EMBEDDING_ORT_THREADS。
#
# MCP 那份环境变量由 compose 给（EMBEDDING_API_URL / EMBEDDING_MCP_*）。
# 覆盖内置模型：把宿主目录挂进来并改 EMBEDDING_MODEL_PATH 即可，例如
#   -v /srv/my-model:/opt/model:ro  且  EMBEDDING_MODEL_PATH=/opt/model

EXPOSE 8001 8103
VOLUME ["/data"]

HEALTHCHECK --interval=30s --timeout=5s --start-period=40s --retries=3 \
    CMD curl -sf http://localhost:8001/health || exit 1

CMD ["python", "-m", "web.backend.main"]