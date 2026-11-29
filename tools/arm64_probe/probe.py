"""老 ARM 预检 · 第 1 步：CPU 特性 + onnxruntime 能否 import。

背景：部署目标是**低于 ARMv8.2-A** 的 arm64。onnxruntime 在这个 CPU 级别上出过
Illegal instruction（见 README 里的上游 issue），所以要在真机上先探一次。

关键点是**控制组**：`QEMU_CPU` 如果没被采纳，探针会"看起来通过"，那是假阴性。
所以这里读 `AT_HWCAP` 直接确认模拟出的 CPU 到底有没有 dotprod / FP16。

用法见同目录 README.md。
"""

import ctypes
import os
import platform

# AT_HWCAP = 16 (aarch64)
HWCAP = ctypes.CDLL(None).getauxval(16)

BITS = [
    (1 << 1, "ASIMD     ", "NEON，v8.0 基线，老 ARM 也有"),
    (1 << 9, "FPHP      ", "FP16 运算 —— **ARMv8.2 新增**，老 ARM 没有"),
    (1 << 10, "ASIMDHP   ", "NEON FP16 —— 同样 v8.2"),
    (1 << 20, "ASIMDDP   ", "dotprod（int8 矩阵乘加速）—— **v8.2 新增**"),
    (1 << 22, "SVE       ", "可伸缩向量扩展，v8.2+ 且非必需"),
]

print("=" * 68)
print(f"machine       : {platform.machine()}")
print(f"QEMU_CPU      : {os.environ.get('QEMU_CPU', '(未设置)')}")
print(f"HWCAP         : {hex(HWCAP)}")
for bit, name, note in BITS:
    print(f"  {name} = {int(bool(HWCAP & bit))}   {note}")
print("=" * 68)

if os.environ.get("QEMU_CPU"):
    if HWCAP & (1 << 20):
        print("!! 控制组判定：模拟出的 CPU **仍带 dotprod**，QEMU_CPU 未被采纳 -> 结论不可信")
    else:
        print("控制组判定：模拟 CPU 确实没有 dotprod/fp16 -> 本环境能复现老 ARM")
print("=" * 68)

try:
    import numpy  # noqa: F401
    import onnxruntime as ort

    print(f"onnxruntime import OK: {ort.__version__}")
    print(f"providers: {ort.get_available_providers()}")
except BaseException as error:  # noqa: BLE001 - SIGILL 直接杀进程，这里只兜 Python 异常
    print(f"onnxruntime import FAILED: {type(error).__name__}: {error}")

print("=== 第 1 步结束（进程没有以 Illegal instruction 退出）===")
