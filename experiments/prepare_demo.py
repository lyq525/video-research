"""Generate deterministic RANDOM vector fixtures, never accuracy evidence."""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import numpy as np
from backend.services.reranker import normalize_vectors


def prepare(output):
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    if any(output.iterdir()):
        raise FileExistsError("Use an empty run directory")
    rng = np.random.default_rng(42)
    frames = normalize_vectors(rng.normal(size=(30, 8, 512)))
    videos = normalize_vectors(frames.mean(axis=1))
    ids = np.array([f"synthetic_{i:03d}" for i in range(30)])
    version = np.array(["synthetic-v1-seed42"])
    np.savez(output / "snapshot.npz", video_ids=ids, video_vecs=videos, frame_vecs=frames,
             model_version=version, source=np.array(["synthetic"]))
    query_ids = np.array([f"q{i}" for i in range(6)])
    np.savez(output / "queries.npz", query_ids=query_ids, query_vecs=frames[:6, 0],
             query_texts=np.array([f"SYNTHETIC vector fixture {i}" for i in range(6)]),
             model_version=version, source=np.array(["synthetic"]))
    annotations = {"schema_version": 1, "source": "synthetic", "queries": [
        {"id": f"q{i}", "query": f"SYNTHETIC vector fixture {i}", "positive_ids": [str(ids[i])],
         "split": "test"} for i in range(6)]}
    (output / "annotations.json").write_text(json.dumps(annotations, indent=2), encoding="utf-8")
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True)
    print(prepare(parser.parse_args().output))
