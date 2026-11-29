"""按需下载 EmbeddingGemma 2 的 ONNX int8 编码器。

为什么单独做成脚本而不是写在 Dockerfile 里（heredoc 或 `python -c`）：

* Dockerfile 里的 ``RUN <<'PY'`` 依赖 dockerfile frontend 版本，我们这里实测**没生效**
  （内容被当成 sh 命令执行），排查成本高；
* 这个脚本在容器外也能用：本地开发、内网离线取模型、以及"挂载覆盖内置模型"时
  提前把目录准备好，都走同一份逻辑。

只取推理真正需要的文件：上游 ``onnx-community/embeddinggemma-2-ONNX`` 仓库里还有
fp32/fp16/q4/audio 等变体，全量算下来 6.1GB —— 不写白名单会一起拖下来。

用法::

    python tools/fetch_model.py --out models/gemmaEmbedding
    python tools/fetch_model.py --out /model --endpoint https://hf-mirror.com
    python tools/fetch_model.py --out /model --check-only    # 只校验现有目录
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

#: 推理必需的 8 个文件。少一个都要在**构建期**就报错，而不是等容器起来才发现。
REQUIRED_FILES = (
    "onnx/model_quantized.onnx",
    "onnx/model_quantized.onnx_data",
    "onnx/vision_encoder_quantized.onnx",
    "onnx/vision_encoder_quantized.onnx_data",
    "config.json",
    "tokenizer.json",
    # 分词器与图像预处理器的配置；processor_config.json 里还嵌着 image_processor 段
    "tokenizer_config.json",
    "processor_config.json",
    "preprocessor_config.json",
    # 只作完整性参考，缺失不算失败（见 OPTIONAL_FILES）
)

OPTIONAL_FILES = ("config_sentence_transformers.json", "chat_template.jinja")

ALLOW_PATTERNS = [
    "onnx/model_quantized.onnx",
    "onnx/model_quantized.onnx_data",
    "onnx/vision_encoder_quantized.onnx",
    "onnx/vision_encoder_quantized.onnx_data",
    "*.json",
    "*.jinja",
]

DEFAULT_REPO = "onnx-community/embeddinggemma-2-ONNX"
#: 钉 commit 而不是 main：换模型会静默改变检索结果，必须显式升级
DEFAULT_REVISION = "daa72c51243991dfcaf9f9137d2c573d8f7790c0"
DEFAULT_ENDPOINT = "https://hf-mirror.com"


def verify(out_dir: Path) -> None:
    """校验必需文件是否齐全。

    Raises:
        SystemExit: 有缺失（打印缺了哪些）
    """
    missing = [name for name in REQUIRED_FILES if not (out_dir / name).is_file()]
    if missing:
        raise SystemExit(
            f"模型目录 {out_dir} 缺少必需文件:\n  "
            + "\n  ".join(missing)
            + "\n（用 python tools/fetch_model.py 下载，或检查挂载的模型目录）"
        )

    total = sum(path.stat().st_size for path in out_dir.rglob("*") if path.is_file())
    absent_optional = [name for name in OPTIONAL_FILES if not (out_dir / name).is_file()]
    print(f"✓ 模型就绪: {out_dir}（{len(REQUIRED_FILES)} 个必需文件齐全，共 {total / 1e6:.0f} MB）")
    if absent_optional:
        print(f"  可选文件缺失（不影响推理）: {absent_optional}")


def download(out_dir: Path, repo: str, revision: str, endpoint: str) -> None:
    """按白名单下载，并清掉 HF 的下载缓存。"""
    os.environ["HF_ENDPOINT"] = endpoint
    try:
        from huggingface_hub import snapshot_download
    except ImportError:  # pragma: no cover - 依赖缺失时给一条可操作提示
        raise SystemExit(
            "需要 huggingface_hub：pip install 'huggingface_hub>=0.30'"
        ) from None

    print(f"从 {endpoint} 下载 {repo}@{revision[:8]} → {out_dir}")
    snapshot_download(
        repo_id=repo,
        revision=revision,
        local_dir=str(out_dir),
        allow_patterns=ALLOW_PATTERNS,
    )

    # 缓存与校验元数据没必要留着（镜像里尤其）
    for junk in (".cache", ".git"):
        target = out_dir / junk
        if target.exists():
            import shutil

            shutil.rmtree(target, ignore_errors=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="下载 EmbeddingGemma 2 ONNX int8 编码器")
    parser.add_argument("--out", required=True, help="输出目录（如 models/gemmaEmbedding）")
    parser.add_argument("--repo", default=DEFAULT_REPO, help=f"HF 仓库（默认 {DEFAULT_REPO}）")
    parser.add_argument(
        "--revision", default=DEFAULT_REVISION, help="commit / tag（默认钉住的 commit）"
    )
    parser.add_argument(
        "--endpoint",
        default=os.getenv("HF_ENDPOINT") or DEFAULT_ENDPOINT,
        help=f"HF 镜像地址（默认 {DEFAULT_ENDPOINT}，可用 HF_ENDPOINT 覆盖）",
    )
    parser.add_argument(
        "--check-only",
        action="store_true",
        help="只校验目录是否齐全，不下载",
    )
    args = parser.parse_args()

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    if args.check_only:
        verify(out_dir)
        return

    # 已经齐了就别再下一次（本地反复跑脚本时很有用）
    if all((out_dir / name).is_file() for name in REQUIRED_FILES):
        print(f"{out_dir} 已包含全部必需文件，跳过下载")
        verify(out_dir)
        return

    download(out_dir, args.repo, args.revision, args.endpoint)
    verify(out_dir)


if __name__ == "__main__":
    sys.exit(main())
