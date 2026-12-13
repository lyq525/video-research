"""Opt-in real local translation + OpenCLIP; never downloads test assets."""
import os
from pathlib import Path

import numpy as np
import pytest

from backend.config import Settings
from backend.encoder.openclip import OpenClipEncoder


@pytest.mark.skipif(not (os.getenv("VIDSCOPE_TEST_OPENCLIP_WEIGHTS") and
                        os.getenv("VIDSCOPE_TEST_TRANSLATION_DIR")),
                    reason="real local OpenCLIP and OPUS-MT files not explicitly selected")
def test_chinese_and_its_actual_english_translation_share_vector_space(tmp_path):
    weights = Path(os.environ["VIDSCOPE_TEST_OPENCLIP_WEIGHTS"]).resolve()
    directory = Path(os.environ["VIDSCOPE_TEST_TRANSLATION_DIR"]).resolve()
    assert weights.is_file() and directory.is_dir()
    encoder = OpenClipEncoder(Settings(data_dir=tmp_path, openclip_weights=str(weights),
        translation_model_dir=str(directory), device=os.getenv("VIDSCOPE_TEST_OPENCLIP_DEVICE", "cpu")))
    image_version = encoder.meta.version
    for text in ("猫在舔毛", "夜晚的城市车流", "咖啡师制作拿铁", "一辆red bus在城市行驶", "一个人在投篮"):
        chinese = encoder.encode_query(text)
        assert chinese.encoded_text and chinese.encoded_text != text and chinese.notes
        assert "♪" not in chinese.encoded_text
        if "投篮" in text:
            assert "basketball" in chinese.encoded_text.lower()
        english = encoder.encode_query(chinese.encoded_text)
        np.testing.assert_allclose(chinese.vector, english.vector, atol=1e-6)
        assert not english.notes
    assert encoder.meta.version == image_version
    assert encoder.info()["language"] == "zh,en"
    assert encoder.query_translator.info()["loaded"]
