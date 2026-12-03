import numpy as np
from types import SimpleNamespace

from backend.repository.index_store import IndexBundle
from backend.services.metadata import encode_title
from backend.services.retrieval import _text_scores


class FakeEncoder:
    concept_ids = ["badminton", "cooking"]

    def encode_query(self, text):
        if "badminton" in text.lower():
            return SimpleNamespace(vector=np.array([1.0, 0.0], dtype=np.float32))
        return SimpleNamespace(vector=np.array([0.0, 1.0], dtype=np.float32))


def test_text_scores_from_precomputed_vectors():
    bundle = IndexBundle(
        video_ids=["v1", "v2"],
        video_vecs=np.zeros((2, 2), dtype=np.float32),
        frame_vecs=np.zeros((2, 0, 2), dtype=np.float32),
        frame_times=np.zeros((2, 0), dtype=np.float32),
        text_vecs=np.array([[1.0, 0.0], [0.0, 1.0]], dtype=np.float32),
        concept_ids=["badminton", "cooking"],
    )
    scores = _text_scores(bundle, np.array([1.0, 0.0], dtype=np.float32))
    assert list(np.round(scores, 3)) == [1.0, 0.0]


def test_text_scores_absent_index_degrades_to_zero():
    bundle = IndexBundle(
        video_ids=["v1"],
        video_vecs=np.zeros((1, 2), dtype=np.float32),
        frame_vecs=np.zeros((1, 0, 2), dtype=np.float32),
        frame_times=np.zeros((1, 0), dtype=np.float32),
        concept_ids=["badminton", "cooking"],
    )
    assert _text_scores(bundle, np.array([1.0, 0.0], dtype=np.float32)).tolist() == [0.0]


def test_encode_title_uses_metadata():
    vector = encode_title(FakeEncoder(), "A person playing badminton", 2)
    assert vector[0] == 1.0 and vector[1] == 0.0


def test_encode_title_skips_placeholder_and_empty():
    assert encode_title(FakeEncoder(), "mixkit-12345", 2).tolist() == [0.0, 0.0]
    assert encode_title(FakeEncoder(), "", 2).tolist() == [0.0, 0.0]
