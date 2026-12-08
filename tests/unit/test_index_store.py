import numpy as np
import pytest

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


def test_restore_complete_backup_after_live_corruption(tmp_path):
    store = make_store(tmp_path)
    original = store.save(make_bundle())
    store.bundle_path.write_bytes(b"broken")
    assert store.load()[1] == "checksum_mismatch"
    restored = store.restore(original)
    loaded, reason = store.load()
    assert reason == "ok" and restored != original
    assert loaded.video_ids == ["a", "b"]
    np.testing.assert_array_equal(loaded.frame_vecs, make_bundle().frame_vecs)


def test_readers_observe_consistent_snapshots_during_saves(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    store = make_store(tmp_path)
    store.save(make_bundle())
    def run(index):
        if index % 3 == 0: store.save(make_bundle())
        loaded, reason = store.load()
        assert reason == "ok" and loaded.video_ids == ["a", "b"]
        loaded.validate()
    with ThreadPoolExecutor(max_workers=4) as workers: list(workers.map(run, range(15)))


def test_restore_rejects_wrong_checksum_and_path_traversal(tmp_path):
    store = make_store(tmp_path)
    version = store.save(make_bundle())
    (store.backups_dir / f"index-{version}.npz").write_bytes(b"bad")
    with pytest.raises(ValueError, match="checksum"): store.restore(version)
    with pytest.raises(ValueError, match="invalid_backup"): store.restore("../index")


def test_backup_pruning_keeps_matching_pairs(tmp_path):
    store = make_store(tmp_path)
    for _ in range(5): store.save(make_bundle(), keep_backups=2)
    assert len(list(store.backups_dir.glob("*.npz"))) == 2
    assert {p.stem for p in store.backups_dir.glob("*.npz")} == {p.stem for p in store.backups_dir.glob("*.json")}


def test_backup_kept(tmp_path):
    store = make_store(tmp_path)
    store.save(make_bundle())
    store.save(make_bundle())
    assert len(list((tmp_path / "backups").glob("index-*.npz"))) >= 1


def test_same_size_saves_have_unique_versions(tmp_path):
    store = make_store(tmp_path)
    first = store.save(make_bundle())
    second = store.save(make_bundle())
    assert first != second


@pytest.mark.parametrize("field,value", [
    ("video_ids", ["a", "a"]),
    ("frame_vecs", np.zeros((1, 2, 2))),
    ("frame_times", np.zeros((2, 1))),
    ("text_vecs", np.zeros((2, 3))),
    ("concept_ids", ["y", "y"]),
    ("video_vecs", np.array([[np.nan, 0], [0, 1]])),
])
def test_save_rejects_inconsistent_bundle(tmp_path, field, value):
    bundle = make_bundle()
    setattr(bundle, field, value)
    with pytest.raises(ValueError):
        make_store(tmp_path).save(bundle)


def test_load_rejects_bad_mapping_even_with_matching_checksum(tmp_path):
    import hashlib
    import json

    store = make_store(tmp_path)
    store.save(make_bundle())
    with np.load(store.bundle_path, allow_pickle=False) as data:
        arrays = {key: data[key] for key in data.files}
    arrays["video_ids"] = np.array(["a", "a"])
    np.savez(store.bundle_path, **arrays)
    meta = json.loads(store.meta_path.read_text(encoding="utf-8"))
    meta["sha256"] = hashlib.sha256(store.bundle_path.read_bytes()).hexdigest()
    store.meta_path.write_text(json.dumps(meta), encoding="utf-8")
    loaded, reason = store.load()
    assert loaded is None and reason == "duplicate_video_id"
