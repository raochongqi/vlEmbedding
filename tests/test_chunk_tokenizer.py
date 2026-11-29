"""测试分块用的 token 估算器（src/chunk_tokenizer.py）。

背景：分块默认用 tiktoken cl100k_base 计数，而模型用的是自己的分词器，
中文下 cl100k 高估约 1.3–1.8 倍。本模块让分块计数改用模型自带分词器。
"""

import pytest

from src.chunk_tokenizer import (
    CL100K,
    MODEL,
    configure_chunk_tokenizer,
    make_hf_token_estimator,
)
from src.config import MODEL_PATH_ENV
from src.md_ast.transforms import (
    estimate_tokens,
    get_token_estimator,
    set_token_estimator,
)


@pytest.fixture(autouse=True)
def restore_estimator():
    """每个用例后恢复默认估算器，避免全局状态污染其他测试。"""
    yield
    set_token_estimator(None)


class FakeTokenizer:
    """按字符数计数的假分词器，便于断言。"""

    def __call__(self, text, padding=False):
        return {"input_ids": list(range(len(text)))}


class TestEstimatorProtocol:
    def test_default_is_cl100k(self):
        assert get_token_estimator() is not None
        assert estimate_tokens("hello world") > 0

    def test_set_custom_estimator(self):
        set_token_estimator(lambda text: len(text))
        assert estimate_tokens("abcd") == 4

    def test_set_none_restores_default(self):
        set_token_estimator(lambda text: 999)
        assert estimate_tokens("abcd") == 999
        set_token_estimator(None)
        assert estimate_tokens("abcd") != 999

    def test_make_hf_token_estimator(self):
        estimator = make_hf_token_estimator(FakeTokenizer())
        assert estimator("abcde") == 5

    def test_make_hf_token_estimator_handles_empty(self):
        estimator = make_hf_token_estimator(FakeTokenizer())
        assert estimator("") == 0


class TestConfigure:
    def test_cl100k_mode(self):
        assert configure_chunk_tokenizer(CL100K) == CL100K
        assert estimate_tokens("hello") > 0

    def test_invalid_mode_raises(self):
        with pytest.raises(ValueError, match="cl100k"):
            configure_chunk_tokenizer("nope")

    def test_missing_model_dir_falls_back_to_cl100k(self, tmp_path, monkeypatch):
        monkeypatch.setenv(MODEL_PATH_ENV, str(tmp_path))
        assert configure_chunk_tokenizer(MODEL) == CL100K

    def test_env_var_selects_cl100k(self, monkeypatch):
        monkeypatch.setenv("EMBEDDING_TOKEN_ESTIMATOR", CL100K)
        assert configure_chunk_tokenizer() == CL100K

    def test_invalid_env_var_raises(self, monkeypatch):
        monkeypatch.setenv("EMBEDDING_TOKEN_ESTIMATOR", "bogus")
        with pytest.raises(ValueError, match="cl100k"):
            configure_chunk_tokenizer()


class TestWithRealModel:
    """模型目录存在时，模型分词器应真的生效。"""

    MODEL_DIR = "models/gemmaEmbedding"

    def _available(self) -> bool:
        from pathlib import Path

        return (Path(self.MODEL_DIR) / "tokenizer.json").is_file()

    @pytest.mark.skipif(not _available, reason="模型目录不存在")
    def test_model_mode_loads_real_tokenizer(self, monkeypatch):
        monkeypatch.setenv(MODEL_PATH_ENV, self.MODEL_DIR)
        assert configure_chunk_tokenizer(MODEL) == MODEL

        from transformers import AutoTokenizer

        tokenizer = AutoTokenizer.from_pretrained(self.MODEL_DIR)
        sample = "该组件的入口限流按令牌桶实现，桶容量与补充速率保持稳定。"
        assert estimate_tokens(sample) == len(
            tokenizer(sample, padding=False)["input_ids"]
        )

    @pytest.mark.skipif(not _available, reason="模型目录不存在")
    def test_model_estimator_differs_from_cl100k_for_chinese(self, monkeypatch):
        """中文下两个分词器的计数应当明显不同（cl100k 高估）。"""
        monkeypatch.setenv(MODEL_PATH_ENV, self.MODEL_DIR)
        sample = "该组件的入口限流按令牌桶实现，桶容量与补充速率保持稳定。" * 20

        configure_chunk_tokenizer(CL100K)
        cl100k_count = estimate_tokens(sample)

        configure_chunk_tokenizer(MODEL)
        model_count = estimate_tokens(sample)

        assert cl100k_count != model_count
        assert cl100k_count > model_count, "cl100k 对中文应当高估"


class TestDocumentProcessorWiring:
    def test_document_processor_records_mode(self):
        from src.document_processor import DocumentProcessor

        processor = DocumentProcessor(token_estimator=CL100K)
        assert processor.token_estimator == CL100K

    def test_document_processor_invalid_mode_raises(self):
        from src.document_processor import DocumentProcessor

        with pytest.raises(ValueError):
            DocumentProcessor(token_estimator="bogus")


class TestMaxTokensIsOnlyAGate:
    """回归：``max_tokens`` 只决定"要不要切"，不决定"切多大"。

    ``_split_content`` 用的是字符启发式（``min_chars=100``、硬切 1024 字符），
    因此 64/256/512 会给出**完全相同**的切分结果。
    """

    def _long_paragraph_doc(self) -> bytes:
        para = (
            "该组件的入口限流按令牌桶实现，桶容量与补充速率在发布窗口内保持稳定，"
            "超出部分直接拒绝并计入拒绝计数。"
        ) * 40
        return ("# 长段落文档\n\n" + para + "\n").encode("utf-8")

    def test_small_max_tokens_values_are_indistinguishable(self):
        from src.document_processor import DocumentProcessor

        content = self._long_paragraph_doc()
        sizes = []
        for max_tokens in (64, 256, 512):
            result = DocumentProcessor(token_estimator=CL100K).process(
                content, "long.md", max_tokens=max_tokens
            )
            sizes.append([
                chunk.char_end - chunk.char_start for chunk in result.node_chunks
            ])
        assert sizes[0] == sizes[1] == sizes[2], (
            "max_tokens 只作为切分门限，不应改变片段大小"
        )

    def test_large_max_tokens_skips_splitting_entirely(self):
        from src.document_processor import DocumentProcessor

        content = self._long_paragraph_doc()
        result = DocumentProcessor(token_estimator=CL100K).process(
            content, "long.md", max_tokens=4096
        )
        assert len(result.node_chunks) == 1, "门限未触发时不应切分"
