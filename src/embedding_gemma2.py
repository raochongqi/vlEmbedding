"""EmbeddingGemma 2 多模态嵌入模型封装（ONNX int8 / 纯 CPU）。

只封装模型本身：分词、图像预处理、视觉塔与文本模型的 ONNX 前向、批处理与 MRL 截断。
官方任务前缀通过模块级常量 ``QUERY_PREFIX`` 与 ``format_document`` 提供，并由
``encode_queries`` / ``encode_documents`` 两个薄封装套用。
markdown 图片占位符（``![image_N]``）解析等仓库约定**不属于**本模块职责。

模型目录需包含下列文件（``onnx-community/embeddinggemma-2-ONNX`` 的 int8 导出）::

    config.json, tokenizer.json, processor_config.json
    onnx/model_quantized.onnx(+.onnx_data)            # 文本骨干 + embedder
    onnx/vision_encoder_quantized.onnx(+.onnx_data)   # 视觉塔（load_vision=True 时）

实测契约（都是逐条实测确认过的模型接口约定）：

* 图像 soft token 数是**动态**的（``max_soft_tokens`` 只是预算上限），视觉塔内部已屏蔽
  padding，输出即真实 token 的按序拼接。
* **文本里的每个 ``<|image|>`` 必须先展开成该图 soft token 数个 image token id(258880)
  再送进文本模型**，图像特征按序 1:1 填入。省略展开会让模型返回退化向量——
  用官方 README 的 cats.jpg 参考分数验证过：未展开得到几乎持平的
  ``[0.574, 0.573, 0.578]``，展开后为 ``[0.703, 0.426, 0.461]``（官方参考
  ``[0.740, 0.462, 0.508]``，差值来自 int8/q4 量化）。本类自动完成展开。
* 文本模型输出 ``sentence_embedding`` 是 **768 维且已 L2 归一化**。
* 模型**禁止 fp16**（会静默产生 NaN），本模块用 int8 ONNX + ``check_finite`` 兜底。

用法::

    with EmbeddingGemma2Embedder("models/gemmaEmbedding") as embedder:
        docs = embedder.encode_documents(["正文一", "正文二"])
        query = embedder.encode_queries(["怎么重置密码"])[0]
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Sequence

import numpy as np
import onnxruntime as ort
from PIL import Image
from transformers import AutoImageProcessor, AutoTokenizer

logger = logging.getLogger(__name__)

__all__ = [
    "EmbeddingGemma2Embedder",
    "QUERY_PREFIX",
    "DOCUMENT_PREFIX_TEMPLATE",
    "IMAGE_PLACEHOLDER",
    "format_document",
]

# ---------------------------------------------------------------- 官方任务前缀
QUERY_PREFIX = "task: search result | query: "
DOCUMENT_PREFIX_TEMPLATE = "title: {title} | text: {text}"

# ---------------------------------------------------------------- 模型常量
IMAGE_PLACEHOLDER = "<|image|>"
UNSUPPORTED_PLACEHOLDERS = ("<|video|>", "<|audio|>")

NATIVE_DIM = 768
FEATURE_DIM = 512  # 视觉塔输出维度，同时是文本模型的 hidden size
SUPPORTED_TRUNCATE_DIMS = (128, 256, 512, 768)
SUPPORTED_SOFT_TOKENS = (70, 140, 280, 560, 1120)

TEXT_MODEL_FILE = Path("onnx/model_quantized.onnx")
VISION_MODEL_FILE = Path("onnx/vision_encoder_quantized.onnx")
_REQUIRED_FILES = ("config.json", "tokenizer.json", "processor_config.json")


def _load_image_processor(model_dir: Path) -> Any:
    """载入图像预处理器，**优先用不需要 torch 的 PIL 版**。

    为什么不能直接用 ``AutoImageProcessor.from_pretrained``：这个工厂会做后端可用性
    检查，在本模型上它要求 torch（+torchvision），即使是纯 ONNX 推理、压根用不到
    torch 的路径也一样拒绝加载：

        ImportError: AutoImageProcessor requires the PyTorch library...

    而 ``Gemma4ImageProcessorPil`` 是同一套配置的 PIL/NumPy 实现，实测与
    torchvision 版对比：``image_position_ids`` 与 ``num_soft_tokens_per_image``
    **逐比特一致**，``pixel_values`` 只在 resize 的舍入上有 ≤1/255 的差异
    （均值 1e-7 量级）。

    这一点对容器很关键：省掉 torch + torchvision 让镜像小一个数量级，
    也避开了它们在老 ARM（< ARMv8.2-A）上的兼容风险。

    Args:
        model_dir: 模型目录

    Returns:
        图像预处理器实例

    Raises:
        ImportError: PIL 版与 Auto 版都拿不到
    """
    try:
        from transformers.models.gemma4 import Gemma4ImageProcessorPil

        return Gemma4ImageProcessorPil.from_pretrained(str(model_dir))
    except ImportError as error:  # 该 transformers 版本没有 PIL 版
        logger.info("没有 Gemma4ImageProcessorPil（%s），回落到 AutoImageProcessor", error)
        from transformers import AutoImageProcessor

        return AutoImageProcessor.from_pretrained(str(model_dir))


def format_document(text: str, title: str | None = None) -> str:
    """按官方约定格式化文档文本。

    Args:
        text: 文档正文
        title: 文档标题；无标题时传 None（会写成 ``title: none``）

    Returns:
        形如 ``title: {title} | text: {content}`` 的字符串
    """
    return DOCUMENT_PREFIX_TEMPLATE.format(title=title or "none", text=text)


class EmbeddingGemma2Embedder:
    """EmbeddingGemma 2 的 ONNX int8 封装。

    Attributes:
        dim: 输出向量维度（受 ``truncate_dim`` 影响）
        model_dir: 模型目录
        image_token_id: ``<|image|>`` 对应的 token id
    """

    def __init__(
        self,
        model_name_or_path: str = "models/gemmaEmbedding",
        *,
        batch_size: int = 16,
        max_soft_tokens: int = 280,
        truncate_dim: int | None = None,
        intra_op_num_threads: int | None = None,
        load_vision: bool = True,
        max_context_tokens: int = 8192,
        check_finite: bool = True,
    ) -> None:
        """初始化。

        Args:
            model_name_or_path: 模型目录（含 onnx/ 子目录）
            batch_size: 默认批大小；纯文本批处理可带来约 10 倍吞吐提升
            max_soft_tokens: 每张图的视觉 soft token 预算，取值 70/140/280/560/1120。
                实际 token 数由图像宽高比决定，不超过该预算。
            truncate_dim: MRL 截断维度，None 表示原生 768；可选 512/256/128。
                截断后会自动重新 L2 归一化。
            intra_op_num_threads: ONNX Runtime 线程数，None 用其默认值
            load_vision: 是否加载视觉塔；纯文本场景设 False 可省约 195MB
            max_context_tokens: 共享上下文预算（文本 token + 图片 soft token）
            check_finite: 是否校验输出为有限值

        Raises:
            ValueError: 参数非法
            FileNotFoundError: 模型文件缺失
        """
        if max_soft_tokens not in SUPPORTED_SOFT_TOKENS:
            raise ValueError(
                f"max_soft_tokens 必须是 {SUPPORTED_SOFT_TOKENS} 之一，收到 {max_soft_tokens}"
            )
        if truncate_dim is not None and truncate_dim not in SUPPORTED_TRUNCATE_DIMS:
            raise ValueError(
                f"truncate_dim 必须是 {SUPPORTED_TRUNCATE_DIMS} 之一或 None，收到 {truncate_dim}"
            )
        if batch_size < 1:
            raise ValueError(f"batch_size 必须 >= 1，收到 {batch_size}")
        if max_context_tokens < 1:
            raise ValueError(f"max_context_tokens 必须 >= 1，收到 {max_context_tokens}")

        if truncate_dim == NATIVE_DIM:
            truncate_dim = None

        self.model_dir = Path(model_name_or_path)
        self.batch_size = int(batch_size)
        self.max_soft_tokens = int(max_soft_tokens)
        self.truncate_dim = truncate_dim
        self.load_vision = bool(load_vision)
        self.max_context_tokens = int(max_context_tokens)
        self.check_finite = bool(check_finite)
        self.dim = truncate_dim or NATIVE_DIM

        self._closed = False
        self._check_files()

        # tokenizer 会打印一条 "model type embedding_gemma2 ..." 的告警，属误报，忽略即可。
        self._tokenizer = AutoTokenizer.from_pretrained(str(self.model_dir))
        self._image_processor = (
            _load_image_processor(self.model_dir) if self.load_vision else None
        )

        image_token_id = self._tokenizer.convert_tokens_to_ids(IMAGE_PLACEHOLDER)
        if not isinstance(image_token_id, int) or image_token_id < 0:
            raise ValueError(
                f"分词器不认识 {IMAGE_PLACEHOLDER} 占位符，模型目录可能不匹配"
            )
        self.image_token_id = image_token_id

        session_options = ort.SessionOptions()
        session_options.log_severity_level = 3  # 只保留 error
        if intra_op_num_threads is not None:
            session_options.intra_op_num_threads = int(intra_op_num_threads)

        self._text_session = ort.InferenceSession(
            str(self.model_dir / TEXT_MODEL_FILE),
            session_options,
            providers=["CPUExecutionProvider"],
        )
        self._vision_session: ort.InferenceSession | None = None
        if self.load_vision:
            self._vision_session = ort.InferenceSession(
                str(self.model_dir / VISION_MODEL_FILE),
                session_options,
                providers=["CPUExecutionProvider"],
            )

        text_outputs = {output.name for output in self._text_session.get_outputs()}
        if "sentence_embedding" not in text_outputs:
            raise ValueError(
                f"{TEXT_MODEL_FILE} 缺少 sentence_embedding 输出，实际输出：{sorted(text_outputs)}"
            )

    # ------------------------------------------------------------------ 公开 API
    def encode(
        self,
        items: Sequence[dict[str, Any]],
        *,
        batch_size: int | None = None,
    ) -> np.ndarray:
        """编码一批条目，每个条目产生一个向量。

        Args:
            items: 条目序列，每项形如 ``{"text": str, "image": Sequence[PIL.Image]}``。
                ``image`` 可省略；文本中可自带 ``<|image|>`` 占位符来指定图片位置，
                未提供时图片占位符会追加到文本末尾。
            batch_size: 覆盖实例默认批大小

        Returns:
            ``np.ndarray``，形状 ``[len(items), dim]``，dtype float32，已 L2 归一化

        Raises:
            ValueError: 条目非法、占位符数量不匹配、超出上下文预算等
        """
        self._ensure_open()
        item_list = list(items)
        if not item_list:
            raise ValueError("items 不能为空")

        prepared = [self._prepare_item(item, index) for index, item in enumerate(item_list)]

        size = self.batch_size if batch_size is None else int(batch_size)
        if size < 1:
            raise ValueError(f"batch_size 必须 >= 1，收到 {size}")

        chunks = [
            self._encode_batch(prepared[start : start + size])
            for start in range(0, len(prepared), size)
        ]
        return np.concatenate(chunks, axis=0)

    def encode_queries(
        self, texts: Sequence[str], *, batch_size: int | None = None
    ) -> np.ndarray:
        """用官方检索查询前缀编码查询文本。"""
        return self.encode(
            [{"text": QUERY_PREFIX + text} for text in texts], batch_size=batch_size
        )

    def encode_documents(
        self,
        texts: Sequence[str],
        titles: Sequence[str | None] | None = None,
        *,
        batch_size: int | None = None,
    ) -> np.ndarray:
        """用官方文档格式（``title: ... | text: ...``）编码文档文本。"""
        text_list = list(texts)
        if titles is None:
            title_list: list[str | None] = [None] * len(text_list)
        else:
            title_list = list(titles)
            if len(title_list) != len(text_list):
                raise ValueError(
                    f"titles 数量({len(title_list)})与 texts 数量({len(text_list)})不一致"
                )
        return self.encode(
            [
                {"text": format_document(text, title)}
                for text, title in zip(text_list, title_list)
            ],
            batch_size=batch_size,
        )

    def close(self) -> None:
        """释放 ONNX 会话。调用后实例不可再用于编码。"""
        self._text_session = None
        self._vision_session = None
        self._image_processor = None
        self._tokenizer = None
        self._closed = True

    def __enter__(self) -> "EmbeddingGemma2Embedder":
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    # ------------------------------------------------------------------ 内部实现
    def _check_files(self) -> None:
        missing: list[str] = [
            name for name in _REQUIRED_FILES if not (self.model_dir / name).is_file()
        ]

        text_files = [TEXT_MODEL_FILE, TEXT_MODEL_FILE.with_suffix(".onnx_data")]
        vision_files = [VISION_MODEL_FILE, VISION_MODEL_FILE.with_suffix(".onnx_data")]
        wanted = text_files + (vision_files if self.load_vision else [])
        missing += [str(path) for path in wanted if not (self.model_dir / path).is_file()]

        if missing:
            raise FileNotFoundError(
                f"模型目录 {self.model_dir} 缺少以下文件：{missing}。"
                f"期望结构见 EmbeddingGemma2Embedder 的模块文档字符串。"
            )

    def _ensure_open(self) -> None:
        if self._closed:
            raise RuntimeError("实例已 close()，不能继续使用")

    def _prepare_item(self, item: Any, index: int) -> tuple[str, list[Any]]:
        """校验并规范化单个条目，返回 (text, images)。"""
        if not isinstance(item, dict):
            raise ValueError(f"items[{index}] 必须是 dict，收到 {type(item).__name__}")

        unknown = set(item) - {"text", "image"}
        if unknown:
            raise ValueError(f"items[{index}] 含未知字段 {sorted(unknown)}，仅支持 text / image")

        text = item.get("text") or ""
        if not isinstance(text, str):
            raise ValueError(f"items[{index}] 的 text 必须是 str，收到 {type(text).__name__}")

        images = item.get("image")
        if images is None:
            image_list: list[Any] = []
        elif isinstance(images, (Image.Image, str)):
            image_list = [images]  # 容忍单张图片
        else:
            image_list = list(images)

        if not text and not image_list:
            raise ValueError(f"items[{index}] 的 text 与 image 不能同时为空")

        if image_list and not self.load_vision:
            raise ValueError(
                f"items[{index}] 含图片，但实例构造时 load_vision=False，未加载视觉塔"
            )

        for placeholder in UNSUPPORTED_PLACEHOLDERS:
            if placeholder in text:
                raise ValueError(
                    f"items[{index}] 含 {placeholder} 占位符；本封装不支持视频/音频输入"
                )

        placeholder_count = text.count(IMAGE_PLACEHOLDER)
        if placeholder_count and placeholder_count != len(image_list):
            raise ValueError(
                f"items[{index}] 的 {IMAGE_PLACEHOLDER} 占位符数量({placeholder_count})"
                f"与图片数量({len(image_list)})不一致"
            )
        if image_list and not placeholder_count:
            text = text + IMAGE_PLACEHOLDER * len(image_list)

        return text, image_list

    def _encode_batch(self, prepared: Sequence[tuple[str, list[Any]]]) -> np.ndarray:
        """编码一个 batch，返回 [B, dim]。"""
        texts = [text for text, _ in prepared]
        image_counts = [len(images) for _, images in prepared]
        flat_images = [image for _, images in prepared for image in images]

        # 先跑视觉塔：展开占位符需要每张图的 soft token 数
        if flat_images:
            features, per_image_counts = self._encode_images(flat_images)
        else:
            features, per_image_counts = np.zeros((0, FEATURE_DIM), dtype=np.float32), []

        # 逐行 token 化并展开 <|image|>
        encoded_rows = self._tokenizer(texts, padding=False)["input_ids"]
        rows: list[list[int]] = []
        cursor = 0
        for index, token_ids in enumerate(encoded_rows):
            counts = per_image_counts[cursor : cursor + image_counts[index]]
            cursor += image_counts[index]
            rows.append(self._expand_image_placeholders(list(token_ids), counts, index))

        # 共享上下文预算（右侧 padding 前检查）
        for index, row in enumerate(rows):
            if len(row) > self.max_context_tokens:
                raise ValueError(
                    f"items[{index}] 展开后长度 {len(row)} 超出上下文预算 "
                    f"{self.max_context_tokens}（文本 token + 图片 soft token 共享该预算）。"
                    f"请减小分块长度、图片数量或 max_soft_tokens。"
                )

        width = max(len(row) for row in rows)
        input_ids = np.zeros((len(rows), width), dtype=np.int64)
        attention_mask = np.zeros((len(rows), width), dtype=np.int64)
        for index, row in enumerate(rows):
            input_ids[index, : len(row)] = row
            attention_mask[index, : len(row)] = 1

        outputs = self._text_session.run(
            ["sentence_embedding"],
            {
                "input_ids": input_ids,
                "attention_mask": attention_mask,
                "image_features": features,
                "video_features": np.zeros((0, FEATURE_DIM), dtype=np.float32),
                "audio_features": np.zeros((0, FEATURE_DIM), dtype=np.float32),
            },
        )
        return self._postprocess(np.asarray(outputs[0], dtype=np.float32))

    def _expand_image_placeholders(
        self, token_ids: list[int], soft_token_counts: Sequence[int], index: int
    ) -> list[int]:
        """把每个 ``<|image|>`` 展开成对应数量的 image token。

        文本模型按 1:1 把 ``image_features`` 填入展开后的 image token 位置，
        因此展开是必需的（见模块文档字符串）。
        """
        positions = [position for position, token in enumerate(token_ids) if token == self.image_token_id]
        if len(positions) != len(soft_token_counts):
            raise ValueError(
                f"items[{index}] 分词后得到 {len(positions)} 个 image token，"
                f"但有 {len(soft_token_counts)} 张图片"
            )

        expanded: list[int] = []
        cursor = 0
        for position, count in zip(positions, soft_token_counts):
            expanded.extend(token_ids[cursor:position])
            expanded.extend([self.image_token_id] * count)
            cursor = position + 1
        expanded.extend(token_ids[cursor:])
        return expanded

    def _encode_images(self, images: Sequence[Any]) -> tuple[np.ndarray, list[int]]:
        """跑视觉塔，返回 (image_features[ΣN, 512], 每张图的 soft token 数)。"""
        processed = self._image_processor(
            images=list(images),
            max_soft_tokens=self.max_soft_tokens,
            return_tensors="np",
        )
        pixel_values = np.asarray(processed["pixel_values"], dtype=np.float32)
        # 处理器输出名是 image_position_ids，ONNX 图输入名是 pixel_position_ids
        pixel_position_ids = np.asarray(processed["image_position_ids"], dtype=np.int64)

        features = self._vision_session.run(
            ["image_features"],
            {"pixel_values": pixel_values, "pixel_position_ids": pixel_position_ids},
        )[0]
        features = np.asarray(features, dtype=np.float32)

        counts = [int(value) for value in np.atleast_1d(processed["num_soft_tokens_per_image"])]
        if features.shape[0] != sum(counts):
            raise ValueError(
                f"视觉塔输出行数({features.shape[0]})与 soft token 计数之和({sum(counts)})不一致"
            )
        return features, counts

    def _postprocess(self, embeddings: np.ndarray) -> np.ndarray:
        """截断 + 重新归一化 + 有限性校验。"""
        if self.check_finite and not np.isfinite(embeddings).all():
            raise ValueError(
                "模型输出包含 NaN/Inf。请确认使用的是 int8/fp32 权重——"
                "EmbeddingGemma 2 在 fp16 下会静默产生 NaN。"
            )

        if self.truncate_dim is None:
            return embeddings

        truncated = embeddings[:, : self.truncate_dim]
        norms = np.linalg.norm(truncated, axis=1, keepdims=True)
        return truncated / np.maximum(norms, 1e-12)
