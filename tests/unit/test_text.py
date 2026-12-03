from pathlib import Path

import numpy as np
import pytest

from backend.config import PROJECT_ROOT
from backend.encoder.text import CharNgramEncoder, Lexicon, normalize_text


@pytest.fixture(scope="module")
def lexicon() -> Lexicon:
    return Lexicon(PROJECT_ROOT / "backend" / "encoder" / "data" / "concepts.json")


def test_normalize_handles_width_and_punctuation():
    assert normalize_text("  Ａ person，PLAYING badminton! ") == "a person playing badminton"


def test_english_alias_and_parent_expansion(lexicon: Lexicon):
    scores, terms = lexicon.match("a person playing badminton indoors")
    assert scores["badminton"] > 0
    assert scores["sport"] > 0
    assert scores["indoor"] > 0
    assert "badminton" in terms["badminton"]


def test_chinese_aliases(lexicon: Lexicon):
    scores, _ = lexicon.match("海边日落")
    assert scores["beach"] > 0 and scores["sunset"] > 0


def test_unknown_query_returns_empty(lexicon: Lexicon):
    scores, _ = lexicon.match("zzz qqq")
    assert scores == {}


def test_ngram_encoder_is_deterministic_and_normalized():
    encoder = CharNgramEncoder(4096)
    a = encoder.encode("playing badminton")
    b = encoder.encode("playing badminton")
    assert np.allclose(a, b)
    assert abs(float(np.linalg.norm(a)) - 1.0) < 1e-5
    assert (a > 0).sum() > 5


def test_ngram_tolerates_typos():
    encoder = CharNgramEncoder(4096)
    a = encoder.encode("badminton")
    b = encoder.encode("badmintn")
    assert float(a @ b) > 0.3
