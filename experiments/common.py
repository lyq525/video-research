"""Shared strict data contracts for reproducible offline evaluation."""
from __future__ import annotations

import csv
import json
import platform
from pathlib import Path

import numpy as np


def unique_strings(values, name):
    if not isinstance(values, (list, tuple)):
        raise ValueError(f"{name}: expected a list of strings")
    values = list(values)
    if any(not isinstance(v, str) or not v.strip() for v in values) or len(set(values)) != len(values):
        raise ValueError(f"{name}: expected unique nonempty strings")
    return values


def load_vectors(snapshot_path, query_path, annotations_path, split="test"):
    with np.load(snapshot_path, allow_pickle=False) as data:
        ids = unique_strings(data["video_ids"].tolist(), "video_ids")
        videos = np.asarray(data["video_vecs"], dtype=np.float32)
        frames = np.asarray(data["frame_vecs"], dtype=np.float32)
        model = str(data["model_version"].reshape(-1)[0])
        source = str(data["source"].reshape(-1)[0]) if "source" in data else "precomputed"
    with np.load(query_path, allow_pickle=False) as data:
        query_ids = unique_strings(data["query_ids"].tolist(), "query_ids")
        query_texts = data["query_texts"].tolist()
        queries = np.asarray(data["query_vecs"], dtype=np.float32)
        query_model = str(data["model_version"].reshape(-1)[0])
        query_source = str(data["source"].reshape(-1)[0]) if "source" in data else "precomputed"
    if not model or model != query_model:
        raise ValueError("snapshot/query model_version must match and be nonempty")
    if not isinstance(query_texts, list) or len(query_texts) != len(query_ids):
        raise ValueError("query_texts must align with query_ids")
    if videos.ndim != 2 or len(videos) != len(ids) or not len(ids):
        raise ValueError("snapshot must contain a nonempty (N,D) video matrix aligned with IDs")
    if queries.shape != (len(query_ids), videos.shape[1]) or not np.isfinite(queries).all():
        raise ValueError("query matrix shape/values do not match snapshot")
    if np.any(np.linalg.norm(queries.astype(np.float64), axis=1) == 0):
        raise ValueError("zero query vector cannot be evaluated as a valid query")
    annotations = json.loads(Path(annotations_path).read_text(encoding="utf-8"))
    if annotations.get("schema_version") != 1:
        raise ValueError("annotation schema_version must be 1")
    records = annotations.get("queries", [])
    if not isinstance(records, list) or any(not isinstance(row, dict) for row in records):
        raise ValueError("queries must be a list of records")
    unique_strings([row["id"] for row in records], "annotation query IDs")
    known_ids, query_position = set(ids), {v: i for i, v in enumerate(query_ids)}
    selected = []
    for row in records:
        if row.get("split", "test") not in {"test", "validation"}:
            raise ValueError("query split must be test or validation")
        if not isinstance(row.get("query"), str) or not row["query"].strip():
            raise ValueError("each annotation needs query text")
        positives = unique_strings(row.get("positive_ids", []), "positive_ids")
        if not positives or not set(positives) <= known_ids:
            raise ValueError(f"unknown or empty positive_ids for {row['id']}")
        if row["id"] not in query_position:
            raise ValueError(f"missing query vector for {row['id']}")
        if row["query"] != query_texts[query_position[row["id"]]]:
            raise ValueError(f"stale query vector text for {row['id']}; re-encode after editing annotations")
        if row.get("split", "test") == split:
            selected.append((row, queries[query_position[row["id"]]]))
    if not selected:
        raise ValueError(f"no queries for split={split}")
    synthetic = "synthetic" in source.lower() or "synthetic" in query_source.lower() or annotations.get("source") == "synthetic"
    return ids, videos, frames, selected, model, synthetic


def ranking_metrics(ranked, positives):
    relevant = set(positives)
    if not relevant:
        raise ValueError("positive set cannot be empty")
    return {
        "hit_at_1": float(bool(ranked) and ranked[0] in relevant),
        "recall_at_1": len(set(ranked[:1]) & relevant) / len(relevant),
        "recall_at_5": len(set(ranked[:5]) & relevant) / len(relevant),
        "mrr_at_k": next((1 / (i + 1) for i, vid in enumerate(ranked) if vid in relevant), 0.0),
    }


def timings(values):
    return {"mean_ms": float(np.mean(values)), "p50_ms": float(np.percentile(values, 50)),
            "p95_ms": float(np.percentile(values, 95)), "samples": len(values)}


def write_report(output, summary, rows):
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    # An experiment directory is a run, not a destination to overwrite silently.
    if (output / "summary.json").exists() or (output / "raw.csv").exists():
        raise FileExistsError("Choose a new output run directory; existing results are preserved")
    summary = {**summary, "environment": {"python": platform.python_version(), "numpy": np.__version__, "platform": platform.platform()}}
    (output / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    if rows:
        with (output / "raw.csv").open("w", newline="", encoding="utf-8-sig") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
            writer.writeheader()
            # Human query text may be opened in Excel; preserve it as text.
            writer.writerows({key: "'" + value if isinstance(value, str) and value.startswith(("=", "+", "-", "@", "\t", "\r")) else value
                              for key, value in row.items()} for row in rows)
    return summary
