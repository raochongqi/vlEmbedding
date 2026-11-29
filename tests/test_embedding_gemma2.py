"""EmbeddingGemma2Embedder 的测试。

需要在 ``models/gemmaEmbedding`` 下存在 int8 ONNX 模型；缺失时整组跳过。

运行::

    python -m pytest tests/test_embedding_gemma2.py -v
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

from src.embedding_gemma2 import (
    DOCUMENT_PREFIX_TEMPLATE,
    IMAGE_PLACEHOLDER,
    QUERY_PREFIX,
    EmbeddingGemma2Embedder,
    format_document,
)

MODEL_DIR = "models/gemmaEmbedding"


def _model_available() -> bool:
    onnx_dir = Path(MODEL_DIR) / "onnx"
    return (onnx_dir / "model_quantized.onnx").is_file() and (
        onnx_dir / "vision_encoder_quantized.onnx"
    ).is_file()


pytestmark = pytest.mark.skipif(
    not _model_available(), reason=f"{MODEL_DIR} 下的 int8 ONNX 模型不存在"
)


@pytest.fixture(scope="module")
def embedder():
    with EmbeddingGemma2Embedder(MODEL_DIR, batch_size=4) as instance:
        yield instance


def _image(color: tuple[int, int, int], size: tuple[int, int] = (640, 480)) -> Image.Image:
    image = Image.new("RGB", size, (240, 240, 240))
    ImageDraw.Draw(image).rectangle([200, 120, 440, 360], fill=color)
    return image


def _cos(a: np.ndarray, b: np.ndarray) -> float:
    return float(a @ b / (np.linalg.norm(a) * np.linalg.norm(b)))


# --------------------------------------------------------------------- 纯文本
def test_text_encoding_shape_and_norm(embedder):
    vectors = embedder.encode_queries(["如何重置账号密码", "怎么更新账单信息"])
    assert vectors.shape == (2, 768)
    assert vectors.dtype == np.float32
    assert np.allclose(np.linalg.norm(vectors, axis=1), 1.0, atol=1e-4)


def test_batch_padding_does_not_change_result(embedder):
    text = "title: none | text: 在登录页点击忘记密码，即可收到重置链接。"
    alone = embedder.encode([{"text": text}], batch_size=1)[0]
    padded_batch = embedder.encode(
        [
            {"text": text},
            {"text": "title: none | text: " + "用于制造 padding 差异的长文本。" * 40},
        ]
    )
    assert _cos(alone, padded_batch[0]) > 0.9999


def test_query_prefix_matches_manual(embedder):
    text = "怎么重置密码"
    auto = embedder.encode_queries([text])[0]
    manual = embedder.encode([{"text": QUERY_PREFIX + text}])[0]
    assert np.allclose(auto, manual)


def test_document_helpers(embedder):
    assert format_document("正文") == "title: none | text: 正文"
    assert format_document("正文", "标题") == "title: 标题 | text: 正文"
    assert DOCUMENT_PREFIX_TEMPLATE.format(title="t", text="x") == "title: t | text: x"

    auto = embedder.encode_documents(["正文内容"])
    manual = embedder.encode([{"text": format_document("正文内容")}])
    assert np.allclose(auto, manual)


def test_truncate_dim_is_renormalized():
    with EmbeddingGemma2Embedder(MODEL_DIR, truncate_dim=256) as embedder:
        vectors = embedder.encode_queries(["截断维度测试"])
    assert vectors.shape == (1, 256)
    assert np.isclose(np.linalg.norm(vectors[0]), 1.0, atol=1e-4)


# --------------------------------------------------------------------- 图文混合
def test_image_changes_embedding(embedder):
    text = "task: search result | query: 一只动物"
    text_only = embedder.encode([{"text": text}])[0]
    red = embedder.encode([{"text": text, "image": [_image((200, 40, 40))]}])[0]
    blue = embedder.encode([{"text": text, "image": [_image((40, 40, 200))]}])[0]

    assert _cos(text_only, red) < 0.99  # 加图后向量明显变化
    assert _cos(red, blue) < 0.999  # 换图后向量变化


def test_multimodal_batch_matches_single(embedder):
    """混合批处理（不同宽高比的图分属不同行）应与逐条编码一致。"""
    items = [
        {"text": f"title: none | text: 文档{index} {IMAGE_PLACEHOLDER}", "image": [_image(color, size)]}
        for index, (color, size) in enumerate(
            [
                ((200, 40, 40), (640, 480)),
                ((40, 200, 40), (300, 900)),
                ((40, 40, 200), (1024, 200)),
            ]
        )
    ]
    mixed = embedder.encode(items, batch_size=3)
    assert mixed.shape == (3, 768)

    for index, item in enumerate(items):
        single = embedder.encode([item], batch_size=1)[0]
        assert _cos(mixed[index], single) > 0.9999, f"第 {index} 行批处理与逐条结果不一致"


def test_multi_image_single_embedding(embedder):
    text = f"一只动物 {IMAGE_PLACEHOLDER} 和 {IMAGE_PLACEHOLDER}"
    two_images = embedder.encode(
        [{"text": text, "image": [_image((200, 40, 40)), _image((40, 40, 200))]}]
    )
    one_image = embedder.encode([{"text": text.replace(f" 和 {IMAGE_PLACEHOLDER}", ""), "image": [_image((200, 40, 40))]}])
    assert two_images.shape == (1, 768)
    assert _cos(two_images[0], one_image[0]) < 0.999

    # 未提供占位符时，图片占位符应追加到文本末尾
    appended = embedder.encode([{"text": "一只动物", "image": [_image((200, 40, 40))]}])
    explicit = embedder.encode(
        [{"text": "一只动物" + IMAGE_PLACEHOLDER, "image": [_image((200, 40, 40))]}]
    )
    assert np.allclose(appended, explicit)


# --------------------------------------------------------------------- 边界与报错
def test_load_vision_false():
    with EmbeddingGemma2Embedder(MODEL_DIR, load_vision=False) as text_only:
        assert text_only.encode([{"text": "纯文本编码"}]).shape == (1, 768)
        with pytest.raises(ValueError, match="load_vision"):
            text_only.encode(
                [{"text": f"带图 {IMAGE_PLACEHOLDER}", "image": [_image((10, 10, 10))]}]
            )


def test_placeholder_mismatch_raises(embedder):
    # 2 个占位符、1 张图
    with pytest.raises(ValueError, match="占位符数量"):
        embedder.encode(
            [
                {
                    "text": f"图一 {IMAGE_PLACEHOLDER} 图二 {IMAGE_PLACEHOLDER}",
                    "image": [_image((200, 40, 40))],
                }
            ]
        )


def test_context_budget_exceeded():
    with EmbeddingGemma2Embedder(
        MODEL_DIR, load_vision=False, max_context_tokens=8
    ) as text_only:
        with pytest.raises(ValueError, match="上下文预算"):
            text_only.encode([{"text": "这是一段明显超过八个 token 的文本内容"}])


def test_invalid_inputs_raise(embedder):
    with pytest.raises(ValueError, match="不能为空"):
        embedder.encode([])

    with pytest.raises(ValueError, match="不支持视频"):
        embedder.encode([{"text": "视频 <|video|>"}])

    with pytest.raises(ValueError, match="未知字段"):
        embedder.encode([{"text": "内容", "images": []}])

    with pytest.raises(ValueError, match="不能同时为空"):
        embedder.encode([{"text": "", "image": []}])

    with pytest.raises(ValueError, match="text 必须是 str"):
        embedder.encode([{"text": 123}])


def test_constructor_validation():
    with pytest.raises(ValueError, match="truncate_dim"):
        EmbeddingGemma2Embedder(MODEL_DIR, truncate_dim=100)
    with pytest.raises(ValueError, match="max_soft_tokens"):
        EmbeddingGemma2Embedder(MODEL_DIR, max_soft_tokens=123)
    with pytest.raises(ValueError, match="batch_size"):
        EmbeddingGemma2Embedder(MODEL_DIR, batch_size=0)
    with pytest.raises(FileNotFoundError):
        EmbeddingGemma2Embedder("models/不存在的目录")


def test_closed_instance_rejects_use():
    embedder = EmbeddingGemma2Embedder(MODEL_DIR, load_vision=False)
    embedder.close()
    with pytest.raises(RuntimeError, match="close"):
        embedder.encode([{"text": "内容"}])
