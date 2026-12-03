import numpy as np
from types import SimpleNamespace

from backend.repository.index_store import IndexBundle
from backend.services.retrieval import RetrievalService


def test_manual_tag_bonus_matches_query_concepts():
    bundle = IndexBundle(
        video_ids=["v1", "v2", "v3"],
        video_vecs=np.zeros((3, 3), dtype=np.float32),
        frame_vecs=np.zeros((3, 0, 3), dtype=np.float32),
        frame_times=np.zeros((3, 0), dtype=np.float32),
        concept_ids=["badminton", "cooking", "dog"],
    )
    ready = {
        "v1": SimpleNamespace(id="v1", manual_tags=["badminton"]),
        "v2": SimpleNamespace(id="v2", manual_tags=["dog"]),
        "v3": SimpleNamespace(id="v3", manual_tags=[]),
    }
    query = np.array([1.0, 0.0, 0.0], dtype=np.float32)
    bonus = RetrievalService._manual_tag_bonus(None, query, ready, bundle, ["badminton", "cooking", "dog"])
    assert bonus.shape == (3,)
    assert bonus[0] == 1.0
    assert bonus[1] == 0.0
    assert bonus[2] == 0.0


def test_manual_tag_bonus_is_normalized():
    bundle = IndexBundle(
        video_ids=["v1"],
        video_vecs=np.zeros((1, 2), dtype=np.float32),
        frame_vecs=np.zeros((1, 0, 2), dtype=np.float32),
        frame_times=np.zeros((1, 0), dtype=np.float32),
        concept_ids=["a", "b"],
    )
    ready = {"v1": SimpleNamespace(id="v1", manual_tags=["a", "b"])}
    query = np.array([1.0, 1.0], dtype=np.float32) / np.sqrt(2)
    bonus = RetrievalService._manual_tag_bonus(None, query, ready, bundle, ["a", "b"])
    assert abs(float(bonus[0]) - 1.0) < 1e-6
