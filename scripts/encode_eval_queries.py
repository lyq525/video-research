"""Explicit offline query encoding. Requires already prepared local weights.

Not called by tests/startup/experiments. No download or model training.
"""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import numpy as np
from backend.config import Settings
from backend.services.model_provider import ModelProvider
from experiments.common import unique_strings


def export(annotations_path, output, provider):
    annotations = json.loads(Path(annotations_path).read_text(encoding="utf-8"))
    if annotations.get("schema_version") != 1:
        raise ValueError("schema_version must be 1")
    rows = annotations.get("queries", [])
    ids = unique_strings([row["id"] for row in rows], "query IDs")
    texts = [row.get("query") for row in rows]
    if not ids or any(not isinstance(text, str) or not text.strip() for text in texts):
        raise ValueError("each query needs nonempty text")
    output = Path(output)
    if output.exists(): raise FileExistsError(output)
    encoder = provider.require()
    if getattr(encoder, "name", "") != "openclip":
        raise ValueError("Evaluation queries require the selected OpenCLIP encoder")
    vectors = np.stack([encoder.encode_query(text).vector for text in texts]).astype(np.float32)
    if vectors.shape != (len(ids), 512) or not np.isfinite(vectors).all() or np.any(np.linalg.norm(vectors, axis=1) == 0):
        raise ValueError("invalid query embeddings")
    vectors /= np.linalg.norm(vectors.astype(np.float64), axis=1, keepdims=True)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("xb") as handle:
        np.savez(handle, query_ids=np.array(ids), query_texts=np.array(texts), query_vecs=vectors,
                 model_version=np.array([encoder.meta.version]), source=np.array(["precomputed"]))
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--annotations", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    print(export(args.annotations, args.output, ModelProvider(Settings.from_env(), None)))
