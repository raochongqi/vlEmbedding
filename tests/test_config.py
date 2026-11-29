"""测试运行配置（src/config.py）的后端选择与可调项解析。"""

import pytest

from src.config import (
    BACKEND_ENV,
    MAX_SOFT_TOKENS_ENV,
    MODEL_PATH_ENV,
    TRUNCATE_DIM_ENV,
    available_backends,
    get_backend,
)

ENV_KEYS = (BACKEND_ENV, MODEL_PATH_ENV, TRUNCATE_DIM_ENV, MAX_SOFT_TOKENS_ENV)


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    """确保每个用例从干净的环境变量开始。"""
    for key in ENV_KEYS:
        monkeypatch.delenv(key, raising=False)
    yield


class TestBackendSelection:
    def test_default_backend(self):
        """默认（也是唯一）后端是 gemma——容器/边缘目标上没有 GPU。"""
        config = get_backend()
        assert config.name == "gemma"
        assert config.dim == 512

    def test_gemma_backend_defaults_to_512(self):
        """gemma 原生 768，默认 MRL 截断到 512。"""
        config = get_backend("gemma")
        assert config.name == "gemma"
        assert config.native_dim == 768
        assert config.truncate_dim == 512
        assert config.dim == 512
        assert config.max_soft_tokens is None

    def test_env_selects_backend(self, monkeypatch):
        monkeypatch.setenv(BACKEND_ENV, "gemma")
        assert get_backend().name == "gemma"

    def test_case_and_whitespace_tolerated(self, monkeypatch):
        monkeypatch.setenv(BACKEND_ENV, "  GEMMA  ")
        assert get_backend().name == "gemma"

    def test_unknown_backend_raises(self):
        with pytest.raises(ValueError, match="未知的"):
            get_backend("nope")

    def test_available_backends(self):
        assert available_backends() == ["gemma"]

    def test_model_path_override(self, monkeypatch):
        monkeypatch.setenv(MODEL_PATH_ENV, "/tmp/custom-model")
        assert get_backend("gemma").model_path == "/tmp/custom-model"


class TestTruncateDim:
    def test_default_is_512(self):
        assert get_backend("gemma").truncate_dim == 512
        assert get_backend("gemma").dim == 512

    def test_truncate_reduces_dim(self, monkeypatch):
        monkeypatch.setenv(TRUNCATE_DIM_ENV, "256")
        config = get_backend("gemma")
        assert config.truncate_dim == 256
        assert config.dim == 256

    def test_truncate_128_allowed_but_not_default(self, monkeypatch):
        monkeypatch.setenv(TRUNCATE_DIM_ENV, "128")
        assert get_backend("gemma").dim == 128

    def test_truncate_768_normalized_to_none(self, monkeypatch):
        """显式要 768 时必须拿到 768，不能回落到默认的 512。"""
        monkeypatch.setenv(TRUNCATE_DIM_ENV, "768")
        config = get_backend("gemma")
        assert config.truncate_dim is None
        assert config.dim == 768

    def test_invalid_truncate_raises(self, monkeypatch):
        monkeypatch.setenv(TRUNCATE_DIM_ENV, "300")
        with pytest.raises(ValueError, match="128/256/512/768"):
            get_backend("gemma")

    def test_non_integer_truncate_raises(self, monkeypatch):
        monkeypatch.setenv(TRUNCATE_DIM_ENV, "abc")
        with pytest.raises(ValueError, match="必须是整数"):
            get_backend("gemma")


class TestMaxSoftTokens:
    """图片编码速度的主要开关（实测 70/140/280 → 1.9s/2.8s/4.8s 每张）。"""

    def test_override(self, monkeypatch):
        monkeypatch.setenv(MAX_SOFT_TOKENS_ENV, "70")
        assert get_backend("gemma").max_soft_tokens == 70

    @pytest.mark.parametrize("value", [70, 140, 280, 560, 1120])
    def test_all_supported_values(self, monkeypatch, value):
        monkeypatch.setenv(MAX_SOFT_TOKENS_ENV, str(value))
        assert get_backend("gemma").max_soft_tokens == value

    def test_unsupported_value_raises(self, monkeypatch):
        monkeypatch.setenv(MAX_SOFT_TOKENS_ENV, "100")
        with pytest.raises(ValueError, match="70, 140, 280, 560, 1120"):
            get_backend("gemma")

    def test_non_integer_raises(self, monkeypatch):
        monkeypatch.setenv(MAX_SOFT_TOKENS_ENV, "many")
        with pytest.raises(ValueError, match="必须是整数"):
            get_backend("gemma")


class TestEmbedderWiring:
    """Embedder 应把配置里的可调项真正传到底层模型。"""

    def test_explicit_max_soft_tokens_reaches_model(self, monkeypatch):
        monkeypatch.setenv(BACKEND_ENV, "gemma")
        from src.embedder import Embedder

        embedder = Embedder(max_soft_tokens=70)
        try:
            assert embedder.model.max_soft_tokens == 70
        finally:
            embedder.close()

    def test_env_max_soft_tokens_reaches_model(self, monkeypatch):
        monkeypatch.setenv(BACKEND_ENV, "gemma")
        monkeypatch.setenv(MAX_SOFT_TOKENS_ENV, "140")
        from src.embedder import Embedder

        embedder = Embedder()
        try:
            assert embedder.model.max_soft_tokens == 140
        finally:
            embedder.close()

    def test_default_is_model_default(self, monkeypatch):
        monkeypatch.setenv(BACKEND_ENV, "gemma")
        from src.embedder import Embedder

        embedder = Embedder()
        try:
            assert embedder.model.max_soft_tokens == 280
        finally:
            embedder.close()

    def test_truncate_dim_reaches_model(self, monkeypatch):
        monkeypatch.setenv(BACKEND_ENV, "gemma")
        monkeypatch.setenv(TRUNCATE_DIM_ENV, "256")
        from src.embedder import Embedder

        embedder = Embedder()
        try:
            assert embedder.model.truncate_dim == 256
            assert embedder.dim == 256
        finally:
            embedder.close()
