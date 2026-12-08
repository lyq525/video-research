from types import SimpleNamespace
import sys

import numpy as np
import pytest

from backend.config import Settings
from backend.domain.models import QueryEncoding
from backend.encoder.model import ModelNotReadyError
from backend.encoder.openclip import OpenClipEncoder, OpenClipFeatureExtractor
from backend.repository.index_store import IndexBundle, IndexStore
from backend.services.indexing import IndexService
from backend.services.model_provider import ModelProvider
from backend.services.retrieval import RetrievalService


def test_openclip_is_default_and_paths_are_isolated(tmp_path):
    current = Settings(data_dir=tmp_path)
    old = current.with_overrides(encoder_backend="local")
    assert current.frames_per_video == 8 and current.alpha == .4
    assert current.features_dir != old.features_dir and current.index_dir != old.index_dir
    assert current.active_model_path.suffix == ".safetensors"
    assert IndexBundle.empty([], 512).video_vecs.shape == (0, 512)


def test_missing_weights_do_not_import_or_download_models(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "open_clip", None)
    settings = Settings(data_dir=tmp_path)
    with pytest.raises(ModelNotReadyError, match="权重不存在"):
        OpenClipEncoder(settings)
    provider = ModelProvider(settings, None)
    assert provider.get() is None and provider.status["error"] == "model_missing"


def test_pooling_normalizes_frames_before_mean_and_rejects_legacy():
    encoder = object.__new__(OpenClipEncoder)
    frames = np.zeros((2, 512), dtype=np.float64)
    frames[0, 0], frames[1, 1] = 100, 2
    video = encoder.encode_video(frames)
    np.testing.assert_allclose(video[:2], np.ones(2) / np.sqrt(2), atol=1e-6)
    assert video.dtype == np.float32
    with pytest.raises(ValueError): encoder.encode_frames(np.ones((8, 589)))
    with pytest.raises(ValueError): encoder.encode_frames(np.zeros((8, 512)))
    frames[0, 0] = np.nan
    with pytest.raises(ValueError): encoder.encode_video(frames)


def test_local_weight_loading_and_rgb_text_inference(tmp_path, monkeypatch):
    torch = pytest.importorskip("torch")
    path = tmp_path / "weights.safetensors"
    path.write_bytes(b"mock checkpoint, never loaded by real open_clip")
    seen = {}
    class FakeModel:
        def eval(self): seen["eval"] = True
        def encode_image(self, images):
            result = torch.ones((len(images), 512))
            result[:, :3] = images
            return result
        def encode_text(self, tokens): return torch.ones((len(tokens), 512))
    def create(name, pretrained, device):
        seen.update(name=name, pretrained=pretrained, device=device)
        def preprocess(image):
            seen["rgb"] = np.asarray(image)[0, 0].tolist()
            return torch.tensor(seen["rgb"], dtype=torch.float32)
        return FakeModel(), None, preprocess
    monkeypatch.setitem(sys.modules, "open_clip", SimpleNamespace(
        create_model_and_transforms=create, get_tokenizer=lambda _: lambda texts: torch.ones((len(texts), 77), dtype=torch.long)))
    settings = Settings(data_dir=tmp_path, openclip_weights=str(path), device="cpu")
    encoder = OpenClipEncoder(settings)
    result = encoder.encode_images([np.array([[[10, 20, 30]]], dtype=np.uint8)])
    assert seen["rgb"] == [30, 20, 10] and seen["eval"]
    assert seen["pretrained"] == str(path) and seen["device"] == "cpu"
    assert result.shape == (1, 512) and result.dtype == np.float32
    assert np.linalg.norm(result[0]) == pytest.approx(1)
    assert encoder.encode_query("a dog").vector.shape == (512,)
    assert encoder.explain(result[0]) == []


def test_short_video_repeats_valid_frame_and_releases_capture(monkeypatch):
    import cv2
    class Capture:
        released = False
        def isOpened(self): return True
        def get(self, key): return 1 if key == cv2.CAP_PROP_FRAME_COUNT else 25
        def set(self, *args): pass
        def read(self): return True, np.zeros((2, 2, 3), dtype=np.uint8)
        def release(self): self.released = True
    cap = Capture()
    monkeypatch.setattr(cv2, "VideoCapture", lambda _: cap)
    encoder = SimpleNamespace(meta=SimpleNamespace(version="mock-v1"), encode_images=lambda frames: np.ones((len(frames), 512), dtype=np.float32))
    extractor = OpenClipFeatureExtractor(SimpleNamespace(require=lambda: encoder))
    features, times, meta, frames = extractor.extract_video("mock", 8)
    assert features.shape == (8, 512) and len(frames) == 8 and cap.released
    assert times.tolist() == [0] * 8 and meta["encoder_version"] == "mock-v1"


def test_openclip_service_has_no_concept_dependency_or_relative_score():
    videos = np.zeros((2, 512), dtype=np.float32)
    videos[:, :2] = [[.8, .6], [.6, .8]]
    frames = np.zeros((2, 1, 512), dtype=np.float32)
    frames[:, 0, :2] = [[0, 1], [1, 0]]
    bundle = IndexBundle(["a", "b"], videos, frames, np.array([[2], [7]]), [], model_version="m", version="v")
    encoder = SimpleNamespace(name="openclip", concept_ids=[], meta=SimpleNamespace(version="m"),
        encode_query=lambda _: QueryEncoding(np.eye(1, 512, dtype=np.float32)[0], (), (), "openclip"))
    ready = [SimpleNamespace(id=vid, title=vid, manual_tags=[], duration_s=10) for vid in bundle.video_ids]
    service = RetrievalService(Settings(enable_faiss=False), SimpleNamespace(all_ready=lambda: ready),
        SimpleNamespace(for_query=lambda *a, **k: pytest.fail("feedback should not affect baseline")),
        SimpleNamespace(ensure_loaded=lambda: bundle), SimpleNamespace(require=lambda: encoder),
        SimpleNamespace(label=lambda value: value))
    single = service.search("a dog", k=2, rerank=False, use_cache=False)
    two = service.search("a dog", k=2, use_cache=False)
    assert [h.video_id for h in single.hits] == ["a", "b"]
    assert [h.video_id for h in two.hits] == ["b", "a"]
    assert two.hits[0].score == pytest.approx(.84)
    assert two.hits[0].best_time_s == 7 and two.hits[0].concepts == ()


def test_rebuild_rejects_cache_from_other_weights_without_overwriting(tmp_path):
    settings = Settings(data_dir=tmp_path)
    settings.ensure_dirs()
    frames = np.ones((8, 512), dtype=np.float32)
    np.savez(settings.features_dir / "a.npz", frames=frames, times=np.arange(8), encoder_version=np.array(["old"]))
    store = IndexStore(settings.index_dir, settings.index_bundle_path, settings.index_meta_path, settings.backups_dir)
    old = IndexBundle(["a"], frames[:1], frames[None], np.arange(8)[None], [], model_version="old")
    store.save(old)
    before = settings.index_bundle_path.read_bytes()
    encoder = SimpleNamespace(meta=SimpleNamespace(version="new"), concept_ids=[])
    index = IndexService(settings, store, SimpleNamespace(all_ready=lambda: [SimpleNamespace(id="a")]),
                         SimpleNamespace(get=lambda: encoder), SimpleNamespace(concept_ids=[]))
    with pytest.raises(Exception, match="缓存"):
        index.rebuild()
    assert settings.index_bundle_path.read_bytes() == before


def test_complete_ingest_cache_reload_and_search_with_mock_image_encoder(tmp_path):
    from tests.conftest import write_video
    from backend.domain.models import Job, JobKind, JobStatus, VideoStatus
    from backend.repository.db import Database
    from backend.repository.videos import VideoRepository
    from backend.services.events import EventBus
    from backend.services.indexing import IngestService
    from backend.services.media import MediaService

    settings = Settings(data_dir=tmp_path, enable_faiss=False)
    settings.ensure_dirs()
    path = write_video(settings.videos_dir / "synthetic.mp4")
    db = Database(settings.db_path); db.initialize()
    videos = VideoRepository(db)
    video = videos.create(video_id="synthetic", title="synthetic fixture", original_name=path.name,
        rel_path="videos/synthetic.mp4", sha256="mock", size_bytes=path.stat().st_size,
        duration_s=2, width=320, height=240, fps=20, status=VideoStatus.QUEUED, label="")
    encoder = object.__new__(OpenClipEncoder)
    encoder.meta = SimpleNamespace(version="mock-encoder")
    def encode_images(frames):
        result = np.zeros((len(frames), 512), dtype=np.float32)
        result[:, :3] = [1, 2, 3]
        return encoder.encode_frames(result)
    encoder.encode_images = encode_images
    provider = SimpleNamespace(require=lambda: encoder, get=lambda: encoder)
    lexicon = SimpleNamespace(concept_ids=[])
    store = IndexStore(settings.index_dir, settings.index_bundle_path, settings.index_meta_path, settings.backups_dir)
    index = IndexService(settings, store, videos, provider, lexicon)
    media = MediaService(settings, OpenClipFeatureExtractor(provider))
    ingest = IngestService(settings, videos, media, provider, index, EventBus())
    job = Job("mock-job", JobKind.INGEST, video.id, JobStatus.RUNNING)
    result = ingest.process(job, lambda _: None, lambda: False)
    assert result["frames"] == 8 and videos.get(video.id).status == VideoStatus.READY
    with np.load(settings.features_dir / "synthetic.npz", allow_pickle=False) as cache:
        assert cache["frames"].shape == (8, 512) and cache["video"].shape == (512,)
        assert str(cache["encoder_version"][0]) == "mock-encoder"
        assert np.linalg.norm(cache["video"]) == pytest.approx(1)
    # Rebuild from cached features, then simulate process restart/loading.
    rebuilt = index.rebuild()
    assert rebuilt.video_ids == ["synthetic"] and rebuilt.dim == 512
    restarted = IndexService(settings, store, videos, provider, lexicon)
    assert restarted.ensure_loaded().video_ids == ["synthetic"]
    encoder.encode_query = lambda _: QueryEncoding(encoder.encode_video(encode_images([None])), (), (), "mock")
    service = RetrievalService(settings, videos, None, restarted, provider, lexicon)
    outcome = service.search("a synthetic video", k=1, use_cache=False)
    assert outcome.hits[0].video_id == "synthetic"
    assert outcome.hits[0].score == pytest.approx(1, abs=1e-6)


def test_health_is_not_ready_after_weights_change(tmp_path):
    from backend.services.system import SystemService
    settings = Settings(data_dir=tmp_path)
    bundle = SimpleNamespace(size=1, version="index-v1", model_version="old-weights")
    provider = SimpleNamespace(status={"ready": True, "model_version": "new-weights"})
    service = SystemService(settings, SimpleNamespace(healthy=lambda: True), None,
        SimpleNamespace(queue_depth=lambda: 0), SimpleNamespace(get_bundle=lambda: bundle),
        provider, None, None, None)
    health = service.health()
    assert health["ready"] is False
    assert health["checks"]["index"]["error"] == "model_index_version_mismatch"
    bundle.model_version = "new-weights"
    assert service.health()["ready"] is True
