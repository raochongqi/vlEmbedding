"""老 ARM 预检 · 第 2 步：真的跑一次 int8 前向。

import 成功不代表内核能跑 —— MLAS 的 int8 GEMM（QgemmS8S8）与 FP16 路径都有可能
在运行期用到 v8.2 指令。这里按模型声明的输入形状构造输入，把**两个编码器**都跑一遍。

模型目录由 --build-context 或环境变量 MODEL_DIR 指定（默认 /model）。
"""

import os
import sys
import time

import numpy as np
import onnxruntime as ort

MODEL = os.environ.get("MODEL_DIR", "/model")

TEXT_MODEL = f"{MODEL}/onnx/model_quantized.onnx"
VISION_MODEL = f"{MODEL}/onnx/vision_encoder_quantized.onnx"


def session(path: str) -> ort.InferenceSession:
    options = ort.SessionOptions()
    options.log_severity_level = 3
    return ort.InferenceSession(path, options, providers=["CPUExecutionProvider"])


def run(label: str, sess: ort.InferenceSession, feeds: dict) -> None:
    print(f"\n--- {label} ---")
    for name, value in feeds.items():
        print(f"  feed {name}: {value.shape} {value.dtype}")
    started = time.perf_counter()
    outputs = sess.run(None, feeds)
    elapsed = time.perf_counter() - started
    print(f"  OK  推理成功，{elapsed * 1000:.0f} ms（模拟执行，无性能参考意义）")
    for meta, value in zip(sess.get_outputs(), outputs):
        array = np.asarray(value)
        print(f"  out {meta.name}: {array.shape} finite={np.isfinite(array).all()}")


for path in (TEXT_MODEL, VISION_MODEL):
    if not os.path.exists(path):
        sys.exit(f"模型不存在: {path}（见本目录 README 的 --build-context 用法）")
    data = path + "_data"
    external = (
        f"，外部权重 {os.path.getsize(data) / 1e6:.0f} MB" if os.path.exists(data) else ""
    )
    print(f"  {os.path.basename(path)}: {os.path.getsize(path) / 1e6:.1f} MB{external}")

print("\n" + "=" * 68)
print("1) 文本编码器（int8 MatMulInteger / DynamicQuantizeLinear 路径）")
print("=" * 68)
text = session(TEXT_MODEL)
run(
    "text forward",
    text,
    {
        "input_ids": np.ones((1, 64), dtype=np.int64) * 100,
        "attention_mask": np.ones((1, 64), dtype=np.int64),
        "image_features": np.zeros((0, 512), dtype=np.float32),
        "video_features": np.zeros((0, 512), dtype=np.float32),
        "audio_features": np.zeros((0, 512), dtype=np.float32),
    },
)

print("\n" + "=" * 68)
print("2) 视觉编码器（int8 卷积 + 注意力）")
print("=" * 68)
vision = session(VISION_MODEL)
run(
    "vision forward",
    vision,
    {
        "pixel_values": np.zeros((1, 35, 768), dtype=np.float32),
        "pixel_position_ids": np.zeros((1, 35, 2), dtype=np.int64),
    },
)

print("\n" + "=" * 68)
print("=== 两个编码器都在这台（模拟）CPU 上跑通，未出现 Illegal instruction ===")
