from types import SimpleNamespace

import numpy as np
import pytest

from backend.config import Settings
from backend.core.errors import ServiceUnavailableError, ValidationError
from backend.domain.models import QueryEncoding
from backend.repository.index_store import IndexBundle
from backend.services.retrieval import RetrievalService
from backend.services.indexing import IndexService
from backend.services.reranker import VectorRetriever


def engine(videos=None, frames=None, ids=None, **kwargs):
    videos = [[0.8, 0.6], [0.6, 0.8]] if videos is None else videos
    frames = [[[0, 1]], [[1, 0]]] if frames is None else frames
    return VectorRetriever(ids or ["a", "b"], np.array(videos), np.array(frames), **kwargs)


def test_two_stage_changes_order_and_keeps_component_scores():
    retriever = engine(backend="numpy")
    single = retriever.search([10, 0], top_k=2, rerank=False)
    two = retriever.search([10, 0], top_k=2)
    assert [hit.video_id for hit in single] == ["a", "b"]
    assert [hit.video_id for hit in two] == ["b", "a"]
    assert two[0].score == pytest.approx(0.4 * 0.6 + 0.6)
    assert two[0].coarse_score == pytest.approx(0.6)
    assert two[0].fine_score == pytest.approx(1)


def test_alpha_endpoints_are_supported():
    retriever = engine()
    assert retriever.search([1, 0], top_k=1, alpha=1)[0].video_id == "a"
    assert retriever.search([1, 0], top_k=1, alpha=0)[0].video_id == "b"


def test_candidates_are_a_hard_boundary_even_with_large_bonus():
    hits = engine().search([1, 0], top_k=1, candidate_k=1, bonuses=[0, 100])
    assert [hit.video_id for hit in hits] == ["a"]


def test_candidate_count_expands_to_top_k_and_caps_at_library_size():
    assert len(engine().search([1, 0], top_k=9, candidate_k=1)) == 2
    assert len(engine().search([1, 0], top_k=2, candidate_k=1)) == 2
    assert engine().search([1, 0], eligible_ids=[]) == []
    hits = engine().search([1, 0], top_k=1, candidate_k=1, eligible_ids=["b"])
    assert [hit.video_id for hit in hits] == ["b"]


def test_explicit_candidate_union_can_lift_beyond_visual_top_k():
    retriever = engine(videos=[[1, 0], [0, 1], [0.7, 0.7]], frames=np.zeros((3, 0, 2)), ids=["a", "b", "c"])
    # 视觉 Top-1 是 a；b 不在视觉候选，但由附加信号候选集带入，并靠 bonus 排到第一。
    hits = retriever.search(
        [1, 0], top_k=2, candidate_k=1, candidate_ids={"b", "c"}, bonuses=[0, 0, 1.0]
    )
    assert [hit.video_id for hit in hits] == ["c", "b"]
    assert hits[0].score > hits[1].score


def test_empty_explicit_candidate_set_returns_empty():
    assert engine().search([1, 0], candidate_ids=set()) == []


def test_scaled_input_becomes_float32_cosine_without_mutating_source():
    videos = np.array([[4., 3.], [6., 8.]], dtype=np.float64)
    original = videos.copy()
    retriever = engine(videos=videos)
    assert retriever.videos.dtype == np.float32 and retriever.videos.flags.c_contiguous
    np.testing.assert_allclose(np.linalg.norm(retriever.videos, axis=1), 1)
    np.testing.assert_array_equal(videos, original)
    hits = retriever.search(np.array([[100, 0]]), rerank=False)
    assert hits[0].coarse_score == pytest.approx(0.8)


def test_padding_cannot_beat_negative_real_frame():
    retriever = engine(frames=[[[-1, 0], [0, 0]], [[0, -1], [0, 0]]])
    hit = next(h for h in retriever.search([1, 0], top_k=2) if h.video_id == "a")
    assert hit.fine_score == -1 and hit.best_frame_index == 0


def test_missing_frames_fall_back_to_coarse():
    hit = engine(frames=np.zeros((2, 0, 2))).search([1, 0], top_k=1)[0]
    assert hit.score == hit.coarse_score and hit.best_frame_index == -1


def test_ties_use_stable_id_after_row_reordering():
    for ids in (["z", "a"], ["a", "z"]):
        retriever = engine(videos=[[1, 0], [1, 0]], ids=ids)
        assert retriever.search([1, 0], top_k=1, candidate_k=1)[0].video_id == "a"


def test_empty_index_and_zero_query():
    retriever = VectorRetriever([], np.empty((0, 512)), np.empty((0, 8, 512)))
    assert retriever.search(np.ones(512)) == []
    assert engine().search([0, 0]) == []


@pytest.mark.parametrize("params", [{"top_k": 0}, {"top_k": -1}, {"top_k": True},
    {"candidate_k": 0}, {"candidate_k": 1.2}, {"alpha": -0.1},
    {"alpha": 1.1}, {"alpha": float("nan")}])
def test_invalid_search_parameters(params):
    with pytest.raises(ValueError):
        engine().search([1, 0], **params)


@pytest.mark.parametrize("query", [[1, 0, 0], [float("nan"), 0], [float("inf"), 0]])
def test_invalid_query(query):
    with pytest.raises(ValueError):
        engine().search(query)


def test_invalid_mapping_and_vectors():
    for kwargs in ({"ids": ["a", "a"]}, {"videos": [[0, 0], [1, 0]]},
                   {"frames": np.zeros((1, 1, 2))}, {"videos": [[np.nan, 1], [1, 0]]}):
        with pytest.raises(ValueError):
            engine(**kwargs)


def test_faiss_matches_numpy_when_already_installed():
    pytest.importorskip("faiss")
    rng = np.random.default_rng(42)
    videos, frames, query = rng.normal(size=(35, 512)), rng.normal(size=(35, 8, 512)), rng.normal(size=512)
    ids = [f"v{i}" for i in range(35)]
    expected = VectorRetriever(ids, videos, frames, backend="numpy").search(query)
    actual = VectorRetriever(ids, videos, frames, backend="faiss").search(query)
    assert [hit.video_id for hit in actual] == [hit.video_id for hit in expected]
    np.testing.assert_allclose([h.score for h in actual], [h.score for h in expected], atol=1e-6)
    for backend in ("numpy", "faiss"):
        tied = engine(videos=[[1, 0], [1, 0]], ids=["z", "a"], backend=backend)
        assert tied.search([1, 0], top_k=1, candidate_k=1)[0].video_id == "a"


def service_fixture():
    bundle = IndexBundle(["a", "b"], np.array([[.8, .6], [.6, .8]]),
                         np.array([[[0, 1]], [[1, 0]]]), np.array([[3], [7]]),
                         ["x", "y"], version="v1", model_version="model1")
    encoder = SimpleNamespace(concept_ids=["x", "y"], meta=SimpleNamespace(version="model1"),
        encode_query=lambda q: QueryEncoding(np.array([1., 0.]), (), (), "mock"))
    ready = [SimpleNamespace(id=vid, title=vid, manual_tags=[], duration_s=10) for vid in ["a", "b"]]
    videos = SimpleNamespace(all_ready=lambda: ready)
    feedback = SimpleNamespace(for_query=lambda *args, **kwargs: [])
    settings = Settings(encoder_backend="local", enable_faiss=False, min_score=-2, candidate_k=1,
                        manual_tag_weight=0, text_signal_weight=0, clip_signal_weight=0)
    service = RetrievalService(settings, videos, feedback, SimpleNamespace(ensure_loaded=lambda: bundle),
                               SimpleNamespace(require=lambda: encoder), SimpleNamespace(label=lambda c: c))
    return service, bundle, encoder, ready


def test_service_switches_cache_keys_and_best_frame_mapping():
    service, _, _, _ = service_fixture()
    one = service.search("q", k=1, candidate_k=1, pure=True)
    two = service.search("q", k=1, candidate_k=2, pure=True)
    assert one.hits[0].video_id == "a" and two.hits[0].video_id == "b"
    assert one.total_candidates == 1 and two.total_candidates == 2
    assert two.hits[0].best_time_s == 7
    assert service.search("q", k=1, candidate_k=2, pure=True).cached
    assert service.search("q", k=1, candidate_k=2, rerank=False, pure=True).hits[0].video_id == "a"


def test_ready_filter_happens_before_top_k_and_cache():
    service, _, _, ready = service_fixture()
    service.search("q", k=1, rerank=False)
    ready.pop(0)
    result = service.search("q", k=1, rerank=False)
    assert not result.cached and result.hits[0].video_id == "b"


def test_pure_mode_skips_feedback_and_extra_signals():
    service, _, _, _ = service_fixture()
    service.feedback.for_query = lambda *a, **k: (_ for _ in ()).throw(AssertionError("feedback called"))
    service.clip_signal = SimpleNamespace(version="x", scores=lambda *a: (_ for _ in ()).throw(AssertionError("clip called")))
    assert service.search("q", k=1, candidate_k=2, pure=True).hits[0].video_id == "b"


def test_model_mapping_mismatch_rejected_and_empty_index_handled():
    service, bundle, encoder, _ = service_fixture()
    encoder.concept_ids = ["y", "x"]
    with pytest.raises(ServiceUnavailableError):
        service.search("q")
    service.index.ensure_loaded = lambda: IndexBundle.empty(["x", "y"])
    assert service.search("q").hits == []


def test_no_cache_means_no_cache_write():
    service, _, _, _ = service_fixture()
    service.search("q", use_cache=False)
    assert service.cache.stats()["size"] == 0


def test_persisted_snapshot_updates_preserve_id_and_reject_mixed_models(tmp_path):
    from backend.repository.index_store import IndexStore

    store = IndexStore(tmp_path, tmp_path / "index.npz", tmp_path / "index.json", tmp_path / "backups")
    index = IndexService(Settings(), store, None, None, None)
    def add(vid, vector, model="m1", concepts=None):
        return index.add(video_id=vid, video_vec=np.array(vector), frame_vec=np.array([vector]),
                         times=np.array([4]), concept_ids=concepts or ["x", "y"], model_version=model)
    add("z", [1, 0])
    old = add("a", [0, 1])
    with pytest.raises(ValueError, match="rebuild"):
        add("b", [1, 0], model="m2")
    with pytest.raises(ValueError, match="rebuild"):
        add("b", [1, 0], concepts=["y", "x"])
    updated = index.update_text("a", np.array([1, 0]))
    assert updated is not old and not old.text_vecs.any()
    assert updated.version != old.version
    assert updated.video_ids == ["z", "a"]
    # A new process/service can append without discarding the persisted rows.
    index = IndexService(Settings(), store, None, None, None)
    replaced = add("z", [0, 2])
    assert replaced.video_ids == ["z", "a"]
    loaded, reason = store.load()
    assert reason == "ok"
    np.testing.assert_array_equal(loaded.video_vecs[0], [0, 2])
    assert loaded.frame_times[0, 0] == 4
    retriever = VectorRetriever(loaded.video_ids, loaded.video_vecs, loaded.frame_vecs)
    assert {h.video_id for h in retriever.search([0, 1])} == {"z", "a"}


@pytest.mark.parametrize("params", [{"k": 0}, {"candidate_k": 0}, {"mode": "oops"}, {"alpha": np.nan}])
def test_service_validates_direct_calls(params):
    service, _, _, _ = service_fixture()
    with pytest.raises(ValidationError):
        service.search("q", **params)


def test_delete_cached_rows_without_encoder_and_restart(tmp_path):
    from backend.repository.index_store import IndexStore
    store = IndexStore(tmp_path, tmp_path / "index.npz", tmp_path / "index.json", tmp_path / "backups")
    index = IndexService(Settings(), store, None, None, None)
    for vid, vector in [("a", [1., 0.]), ("b", [0., 1.])]:
        old = index.add(video_id=vid, video_vec=np.array(vector), frame_vec=np.array([vector]),
                        times=np.array([3.]), concept_ids=[], model_version="m")
    cold = IndexService(Settings(), store, None, None, None)
    deleted = cold.remove("a")
    assert deleted.video_ids == ["b"] and old.video_ids == ["a", "b"]
    assert deleted.version != old.version
    loaded, reason = store.load()
    assert reason == "ok" and loaded.video_ids == ["b"]
    assert VectorRetriever(loaded.video_ids, loaded.video_vecs, loaded.frame_vecs).search([0, 1])[0].video_id == "b"
    empty = cold.remove("b")
    assert empty.size == 0 and empty.dim == 2
    assert store.load()[0].size == 0
