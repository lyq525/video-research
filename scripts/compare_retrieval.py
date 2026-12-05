"""Offline A-module demo or comparison using precomputed vectors only.

python -m scripts.compare_retrieval
python -m scripts.compare_retrieval --index snapshot.npz --query query.npy
Never loads an encoder or fetches weights/data.
"""

from __future__ import annotations

import argparse
import json
import time
from dataclasses import asdict

import numpy as np

from backend.services.reranker import VectorRetriever


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index", help="NPZ: video_ids, video_vecs, frame_vecs")
    parser.add_argument("--query", help="NPY: one query vector from the same encoder")
    parser.add_argument("--k", type=int, default=5)
    parser.add_argument("--candidates", type=int, default=20)
    parser.add_argument("--alpha", type=float, default=0.4)
    parser.add_argument("--backend", choices=["auto", "numpy", "faiss"], default="auto")
    args = parser.parse_args()
    if bool(args.index) != bool(args.query):
        parser.error("--index and --query must be supplied together")
    if args.index:
        with np.load(args.index, allow_pickle=False) as data:
            ids = data["video_ids"].tolist()
            videos, frames = data["video_vecs"], data["frame_vecs"]
        query = np.load(args.query, allow_pickle=False)
        source = "precomputed vectors; caller must ensure same model/version"
    else:
        rng = np.random.default_rng(42)
        ids = [f"mock_{i:03d}" for i in range(30)]
        frames = rng.normal(size=(30, 8, 512)).astype(np.float32)
        frames /= np.linalg.norm(frames, axis=-1, keepdims=True)
        videos = frames.mean(axis=1)
        query = frames[7, 2].copy()
        source = "synthetic 30 videos x 8 frames x 512 dims; not accuracy evidence"
    retriever = VectorRetriever(ids, videos, frames, backend=args.backend)
    result = {"source": source, "backend": retriever.backend, "alpha": args.alpha,
              "candidate_k": args.candidates, "requested_k": args.k}
    for mode in ("single", "two_stage"):
        started = time.perf_counter()
        hits = retriever.search(query, top_k=args.k, candidate_k=args.candidates,
                                alpha=args.alpha, rerank=mode == "two_stage")
        result[mode] = {"elapsed_ms": (time.perf_counter() - started) * 1000,
                        "results": [asdict(hit) for hit in hits]}
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
