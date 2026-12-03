import numpy as np

from backend.repository.index_store import IndexBundle, IndexStore


def make_store(tmp_path):
    return IndexStore(
        tmp_path / "index", tmp_path / "index" / "index.npz",
        tmp_path / "index" / "index.json", tmp_path / "backups",
    )


def make_bundle() -> IndexBundle:
    return IndexBundle(
        video_ids=["a", "b"],
        video_vecs=np.eye(2, dtype=np.float32),
        frame_vecs=np.stack([np.eye(2, dtype=np.float32)] * 2),
        frame_times=np.array([[0, 1], [0, 1]], dtype=np.float32),
        concept_ids=["x", "y"],
        text_vecs=np.array([[1.0, 0.0], [0.0, 1.0]], dtype=np.float32),
    )


def test_roundtrip(tmp_path):
    store = make_store(tmp_path)
    version = store.save(make_bundle())
    loaded, reason = store.load()
    assert reason == "ok"
    assert loaded is not None
    assert loaded.version == version
    assert loaded.video_ids == ["a", "b"]
    assert np.allclose(loaded.video_vecs, np.eye(2))
    assert loaded.text_vecs is not None and np.allclose(loaded.text_vecs, np.eye(2))


def test_checksum_detects_corruption(tmp_path):
    store = make_store(tmp_path)
    store.save(make_bundle())
    with open(store.bundle_path, "ab") as handle:
        handle.write(b"corruption")
    loaded, reason = store.load()
    assert loaded is None
    assert reason == "checksum_mismatch"


def test_missing_index(tmp_path):
    loaded, reason = make_store(tmp_path).load()
    assert loaded is None and reason == "index_missing"


def test_backup_kept(tmp_path):
    store = make_store(tmp_path)
    store.save(make_bundle())
    store.save(make_bundle())
    assert len(list((tmp_path / "backups").glob("index-*.npz"))) >= 1