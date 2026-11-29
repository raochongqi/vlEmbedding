"""Web 接入层后端（FastAPI）。

移植自 ``F:\\programing\\Embedding\\web\\backend``。与原版的差异见各模块文档，
核心三点：

1. **向量维度跟随后端**，不再写死 2048（原版是 qwen/llama.cpp 时代）；
2. **默认本地 Qdrant 模式**（原版默认连 ``localhost:6333`` 的 server，
   开箱即连不上）；需要 REST 与 CLI/MCP 并发时把 ``EMBEDDING_QDRANT_URL`` 设上；
3. **补齐"清库"缺口**：原版 ``DELETE /collections/{name}`` 只删向量、不碰 doc_store，
   也没有"彻底删集合"的手段（换维度后集合打不开）。新增
   ``?drop=true`` 与 ``DELETE /admin/documents``。
"""
