"""Serialization contract tests use a fake; real FAISS has a separate skip."""
import io
import json
from types import SimpleNamespace
import numpy as np
import pytest
from backend.repository.faiss_store import FaissStore
from backend.repository.index_store import IndexBundle


class FakeIndex:
    def __init__(self, dim): self.d, self.ntotal, self.vectors = dim, 0, None
    def add(self, vectors): self.vectors, self.ntotal = vectors.copy(), len(vectors)


def serialize(index):
    stream = io.BytesIO(); np.save(stream, index.vectors, allow_pickle=False)
    return np.frombuffer(stream.getvalue(), dtype=np.uint8)


def deserialize(blob):
    vectors = np.load(io.BytesIO(blob.tobytes()), allow_pickle=False)
    index = FakeIndex(vectors.shape[1]); index.add(vectors)
    return index


@pytest.fixture
def store(tmp_path, monkeypatch):
    fake = SimpleNamespace(IndexFlatIP=FakeIndex, serialize_index=serialize, deserialize_index=deserialize)
    monkeypatch.setattr(FaissStore, "_module", staticmethod(lambda: fake))
    return FaissStore(tmp_path)


def bundle():
    return IndexBundle(["z", "a"], np.eye(2), np.eye(2)[:, None, :], np.zeros((2, 1)), [], model_version="m", version="v1")


def test_versioned_mapping_roundtrip_and_retention(store):
    value = bundle()
    for _ in range(5): store.publish(value)
    loaded, reason = store.load(value)
    assert reason == "ok" and loaded.ntotal == 2
    np.testing.assert_allclose(loaded.vectors, np.eye(2))
    assert len(list(store.directory.glob("snapshot-*"))) == 3
    value.video_ids.reverse()
    assert store.load(value)[1] == "mapping_mismatch"


def test_corruption_rejected_before_deserialization(store):
    value = bundle(); store.publish(value)
    pointer = json.loads(store.pointer.read_text())
    (store.directory / pointer["generation"] / "index.faiss").write_bytes(b"corrupt")
    assert store.load(value)[1] == "checksum_mismatch"
    pointer["generation"] = "../../outside"
    store.pointer.write_text(json.dumps(pointer))
    assert store.load(value)[1] == "invalid_generation"


def test_snapshot_version_mismatch_falls_back(store):
    value = bundle(); store.publish(value); value.version = "new"
    assert store.load(value) == (None, "version_mismatch")


def test_real_faiss_serialization_when_installed(tmp_path):
    pytest.importorskip("faiss")
    store = FaissStore(tmp_path); value = bundle()
    store.publish(value)
    loaded, reason = store.load(value)
    scores, rows = loaded.search(np.array([[1, 0]], dtype=np.float32), 1)
    assert reason == "ok" and rows[0, 0] == 0 and scores[0, 0] == pytest.approx(1.)
