# 老 ARM（低于 ARMv8.2-A）兼容性预检

部署目标是 **arm64 且低于 ARMv8.2-A**（dataManager 的其它服务已因此把 mongodb 钉在
`mongo:4.4.18-focal`）。这条约束对本项目尤其要紧：我们靠 **onnxruntime 跑 int8 量化模型**，
而 onnxruntime 在 aarch64 上出过这个级别 CPU 的 Illegal instruction。

## 为什么需要这个目录

上游证据（都是 issue，不是传闻）：

| 来源 | 关键内容 |
| --- | --- |
| [onnxruntime#23957](https://github.com/microsoft/onnxruntime/issues/23957) | 树莓派 4（Cortex-A72，v8.0）上 `import onnxruntime` 直接 **Illegal instruction** |
| [onnxruntime#18744](https://github.com/microsoft/onnxruntime/issues/18744) | aarch64 构建**无条件**带 `-march=armv8.2-a+fp16`，老 ARM 上无法构建/运行 |
| [onnxruntime#23152](https://github.com/microsoft/onnxruntime/issues/23152) | MLAS 假定所有 arm64 都支持 v8.2（含 FP16） |
| [onnxruntime#24512](https://github.com/microsoft/onnxruntime/issues/24512) | **1.21 回归**：aarch64-1.21.0 Illegal instruction，1.20 正常 |

本机实测（onnxruntime **1.24.4**）：import 通过、两个编码器的真实 int8 前向都通过。
1.21 那个回归在 1.24 上已不复现。

## 怎么跑

关键技巧：**用 `QEMU_CPU` 把模拟出来的 CPU 降到没有 dotprod / FP16**，就能在本机
复现老 ARM 的行为；再用控制组确认 `QEMU_CPU` 真的被采纳，否则是假阴性。

```bash
# 1) 构建（模型走命名构建上下文，不需要把 518MB 拷进构建目录）
docker build -f tools/arm64_probe/Dockerfile \
  --build-context gemma=models/gemmaEmbedding \
  -t vlarm64-probe .

# 2) 第 1 步：CPU 特性 + import（控制组在输出里）
docker run --rm --platform linux/arm64 vlarm64-probe                          # 基线：QEMU max
docker run --rm --platform linux/arm64 -e QEMU_CPU=cortex-a53 vlarm64-probe    # 老 ARM
docker run --rm --platform linux/arm64 -e QEMU_CPU=cortex-a72 vlarm64-probe    # 树莓派 4 那一级

# 3) 第 2 步：真实 int8 前向（两个编码器）
docker run --rm --platform linux/arm64 -e QEMU_CPU=cortex-a53 vlarm64-probe python /probe2.py
```

PowerShell 写法相同，把续行符换成反引号即可。

### 控制组怎么读

`probe.py` 打印 `AT_HWCAP`：

* `QEMU_CPU=max`（默认）→ `ASIMDDP = 1`、`FPHP = 1`
* `QEMU_CPU=cortex-a53/a72` → HWCAP `0x8fb`，`ASIMDDP = 0`、`FPHP = 0`、`SVE = 0`

看到 `控制组判定：模拟 CPU 确实没有 dotprod/fp16` 才说明这次真的在模拟老 ARM；
如果显式设了 `QEMU_CPU` 而 dotprod 仍为 1，说明该变量没生效，**这次的通过结论无效**。

## 本机实测结果（2026-10-13）

第 1、2 步（onnxruntime 与两个编码器的真实 int8 前向）：

| 检查项 | cortex-a53 | cortex-a72 | QEMU max |
| --- | --- | --- | --- |
| 控制组 HWCAP | `0x8fb`（ASIMDDP=0、FPHP=0） | 同左 | ASIMDDP=1、FPHP=1 |
| `import onnxruntime` 1.24.4 | ✅ | ✅ | ✅ |
| 文本编码器 int8 前向 | ✅ 29.9s | ✅ 32.1s | ✅ 49.8s |
| 视觉编码器 int8 前向 | ✅ 20.3s | ✅ 20.5s | ✅ 45.0s |
| 输出是否 finite | ✅ | ✅ | ✅ |

第 3 步（**完整 Embedder**，在 arm64 镜像里用 `EMBEDDING_MAX_SOFT_TOKENS=70` 跑）：

```
后端: gemma 模型=/model 维度=512
模型载入: 24.6s
文本编码完成: 8.5s   -> 文本向量 (512,) 范数=1.000000
图片编码完成: 417.0s -> 图片向量 (512,) 范数=1.000000
[PASS] 完整的嵌入式链路在本平台跑通（无 Illegal instruction，向量有限且已归一化）
```

**结论：完整的嵌入式链路（配置 → 分词器 → PIL 图像预处理器 → 两个 ONNX int8 编码器 →
归一化向量）在低于 ARMv8.2-A 的 CPU 上可运行。** 上面每个秒数都是 QEMU 模拟的产物，
没有性能含义。


## 真机还要再确认一次

QEMU 的 cortex-a53 模型对特性门控是准的（控制组能证明），但它不模拟每一处微架构细节。
所以第一次在真机部署时，跑 `deploy/README.md` 第 7 节那条一行自检命令。

如果真机出现 `Illegal instruction`，按代价从低到高：

1. **换 onnxruntime 版本**：上游 issue 显示过 1.20 可用 / 1.21 回归，说明版本敏感。
   逐个试 1.20 → 1.23 → 最新，用本目录的探针判定。
2. **只对纯文本降级**：文本编码器走的 int8 路径与视觉塔不同，可能一个挂一个不挂
   （`probe2.py` 分两步跑就是为了区分这个）。只挂视觉塔时可以用
   `load_vision=False` 起服务，先保住文本检索。
3. **回落到 llama.cpp + GGUF Q8**：ggml 是**运行期**探测 CPU 特性，是老 ARM 上最稳的路子，
   也是本项目最早的备选。代价是要新写一个后端封装、
   重新验证嵌入质量与契约（`<|image|>` 展开那套）。

## 在 QEMU 下跑完整链路会很慢（不是故障）

`acceptance.py` 走的是完整 Embedder，在**模拟**的 arm64 上（实测数据）：

| 步骤 | 模拟（cortex-a53） | 真机预期 |
| --- | --- | --- |
| 模型载入 | 25–29s | 约 2.5s |
| 文本编码 | 8.5–12s | 约 50ms |
| 图片编码（`max_soft_tokens=70`） | **417s** | 约 1s |
| 图片编码（默认 280） | 十几分钟仍未结束 | 2–5s |

原因不只是"QEMU 慢约 500 倍"：默认预算下视觉塔要处理 **2520** 个 patch token，
而小规模探针只有 35 个 —— 差 72 倍，两者相乘就是小时级。
所以 QEMU 下建议降预算跑：`-e EMBEDDING_MAX_SOFT_TOKENS=70`。

另外**线程池自旋**会被放大：不设上限时宿主机 CPU 能到 **1600%**
（ORT 的 inter-op 池 + numpy/OpenBLAS + tokenizers 的 Rust 线程池各按核数起线程）。
QEMU 下请同时给上（实测 CPU 1600% → 300%，而且**更快**：载入 61→29s、文本 26→12s）：

```bash
docker run --rm --platform linux/arm64 -e QEMU_CPU=cortex-a53 \
  -e EMBEDDING_MAX_SOFT_TOKENS=70 \
  -e EMBEDDING_ORT_THREADS=2 -e OMP_NUM_THREADS=2 \
  -e OPENBLAS_NUM_THREADS=2 -e MKL_NUM_THREADS=2 \
  --entrypoint python vl-embedding-api:latest /app/tools/arm64_probe/acceptance.py
```

踩过的两个反例（别这么配）：`--cpuset-cpus 0-1` 单独用会更慢（`os.cpu_count()` 仍报 16，
16 个线程挤在 2 个核上）；而 cpuset 与上面几个 env 同时给，会以 SIGABRT 崩在
ONNX session 创建处。真机原生执行不需要任何这些限制。

