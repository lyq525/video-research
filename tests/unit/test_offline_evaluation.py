import json
import numpy as np
import pytest

from experiments.common import load_vectors, ranking_metrics, write_report
from experiments.eval_retrieval import evaluate
from experiments.prepare_demo import prepare
from experiments.eval_index import benchmark as index_benchmark
from experiments.eval_latency import benchmark as queue_benchmark


def test_metrics_use_explicit_positives_not_category_labels():
    measured = ranking_metrics(["unrelated", "b", "a", "x", "y"], ["a", "b"])
    assert measured == {"hit_at_1": 0, "recall_at_1": 0, "recall_at_5": 1, "mrr_at_k": .5}
    assert ranking_metrics(["a"], ["a", "b"])["recall_at_1"] == .5


def test_demo_pipeline_is_reproducible_and_marked_synthetic(tmp_path):
    paths = prepare(tmp_path / "vectors")
    summary, rows = evaluate(paths / "snapshot.npz", paths / "queries.npz", paths / "annotations.json", repeats=2)
    assert summary["synthetic"] and summary["queries"] == 6
    assert set(summary["modes"]) == {"single", "two_stage"}
    assert len(rows) == 12
    assert all(row["samples"] == 2 for row in rows)
    assert summary["modes"]["two_stage"]["recall_at_1"] == 1
    result = write_report(tmp_path / "run", summary, rows)
    assert result["environment"]["numpy"]
    assert (tmp_path / "run" / "raw.csv").exists()
    with pytest.raises(FileExistsError): write_report(tmp_path / "run", summary, rows)
    with pytest.raises(FileExistsError): prepare(paths)


@pytest.mark.parametrize("replacement", [[], ["missing"], ["synthetic_000", "synthetic_000"], "synthetic_000", None])
def test_invalid_positive_ids_are_rejected(tmp_path, replacement):
    root = prepare(tmp_path)
    path = root / "annotations.json"
    data = json.loads(path.read_text())
    data["queries"][0]["positive_ids"] = replacement
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError): load_vectors(root / "snapshot.npz", root / "queries.npz", path)


def test_model_version_mismatch_and_missing_split_rejected(tmp_path):
    root = prepare(tmp_path)
    with pytest.raises(ValueError, match="no queries"):
        load_vectors(root / "snapshot.npz", root / "queries.npz", root / "annotations.json", "validation")
    with np.load(root / "queries.npz") as data: arrays = {key: data[key] for key in data.files}
    arrays["model_version"] = np.array(["different-weights"])
    np.savez(root / "queries.npz", **arrays)
    with pytest.raises(ValueError, match="model_version"):
        load_vectors(root / "snapshot.npz", root / "queries.npz", root / "annotations.json")


def test_changed_query_text_requires_reencoding(tmp_path):
    root = prepare(tmp_path)
    path = root / "annotations.json"
    annotations = json.loads(path.read_text())
    annotations["queries"][0]["query"] = "edited text with stale embedding"
    path.write_text(json.dumps(annotations))
    with pytest.raises(ValueError, match="stale query"):
        load_vectors(root / "snapshot.npz", root / "queries.npz", path)


def test_query_export_does_not_overwrite(tmp_path):
    from types import SimpleNamespace
    from scripts.encode_eval_queries import export
    path = tmp_path / "annotations.json"
    path.write_text(json.dumps({"schema_version": 1, "queries": [{"id": "q", "query": "a dog"}]}))
    encoder = SimpleNamespace(name="openclip", meta=SimpleNamespace(version="test-weights"),
        encode_query=lambda text: SimpleNamespace(vector=np.ones(512, dtype=np.float32)))
    provider = SimpleNamespace(require=lambda: encoder)
    output = tmp_path / "queries.npz"
    export(path, output, provider)
    with np.load(output, allow_pickle=False) as data:
        assert data["query_texts"].tolist() == ["a dog"]
        assert data["model_version"].tolist() == ["test-weights"]
        np.testing.assert_allclose(np.linalg.norm(data["query_vecs"], axis=1), [1.], atol=1e-6)
    with pytest.raises(FileExistsError): export(path, output, provider)


def test_index_benchmark_has_raw_measurements_without_semantic_claims():
    summary, rows = index_benchmark(sizes=(8, 16), dim=8, repeats=2, k=5)
    assert summary["synthetic"]
    assert len([row for row in rows if row["backend"] == "numpy"]) == 4
    assert all(row["elapsed_ms"] >= 0 for row in rows)


def test_queue_benchmark_runs_real_persistent_worker():
    summary, rows = queue_benchmark(tasks=2, matrix_size=8, iterations=1)
    assert summary["synthetic"] and len(rows) == 4
    assert {row["mode"] for row in rows} == {"synchronous", "asynchronous"}
    assert all(row["total_ms"] >= row["response_ms"] >= 0 for row in rows)


def test_memory_measurement_is_isolated_and_uses_process_counter():
    from experiments.peak_memory import measure
    result = measure("numpy", 8, 8)
    assert result["process_peak_bytes"] >= result["vector_bytes"] > 0
    assert result["counter"] in {"Windows PeakWorkingSetSize", "ru_maxrss"}
