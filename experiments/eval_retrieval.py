"""Compare single/two-stage search on the same cached vectors and human IDs.

Run: python -m experiments.eval_retrieval --help. Never loads a model.
"""
from __future__ import annotations

import argparse
import json
import time

import numpy as np

from backend.services.reranker import VectorRetriever
from .common import load_vectors, ranking_metrics, timings, write_report


def evaluate(snapshot, queries, annotations, *, top_k=5, candidates=20, alpha=.4,
             repeats=5, backend="numpy", split="test"):
    if top_k < 5 or repeats < 1:
        raise ValueError("top_k >= 5 and repeats >= 1 are required for Recall@5")
    ids, videos, frames, selected, model, synthetic = load_vectors(snapshot, queries, annotations, split)
    index = VectorRetriever(ids, videos, frames, backend=backend)
    rows, summaries = [], {}
    for mode in ("single", "two_stage"):
        metrics, latency = [], []
        for annotation, query in selected:
            index.search(query, top_k=top_k, candidate_k=candidates, rerank=mode == "two_stage", alpha=alpha)
            samples = []
            for _ in range(repeats):
                started = time.perf_counter()
                hits = index.search(query, top_k=top_k, candidate_k=candidates, rerank=mode == "two_stage", alpha=alpha)
                samples.append((time.perf_counter() - started) * 1000)
            ranked = [hit.video_id for hit in hits]
            measure = ranking_metrics(ranked, annotation["positive_ids"])
            metrics.append(measure); latency.extend(samples)
            rows.append({"mode": mode, "query_id": annotation["id"], "query": annotation["query"],
                         "positive_ids": json.dumps(annotation["positive_ids"]), "ranked_ids": json.dumps(ranked),
                         **measure, **timings(samples)})
        summaries[mode] = {**{key: float(np.mean([m[key] for m in metrics])) for key in metrics[0]},
                           "latency": timings(latency)}
    return {"experiment": "retrieval", "synthetic": synthetic, "model_version": model,
            "split": split, "videos": len(ids), "queries": len(selected), "top_k": top_k,
            "candidate_k": candidates, "effective_candidate_k": min(len(ids), max(top_k, candidates)),
            "alpha": alpha, "backend": index.backend, "modes": summaries,
            "notes": ["Synthetic results verify logic only, not semantic quality." if synthetic else "Relevance is defined by explicit human positive_ids.",
                      "Latency excludes disk reads, encoding, index construction, HTTP and UI; query cache is not used.",
                      "Select parameters on validation data, then freeze before evaluating the test split."]}, rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("snapshot", "queries", "annotations", "output"):
        parser.add_argument("--" + name, required=True)
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--candidates", type=int, default=20)
    parser.add_argument("--alpha", type=float, default=.4)
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--backend", choices=["numpy", "auto", "faiss"], default="numpy")
    parser.add_argument("--split", choices=["test", "validation"], default="test")
    args = parser.parse_args()
    summary, rows = evaluate(args.snapshot, args.queries, args.annotations, top_k=args.top_k,
        candidates=args.candidates, alpha=args.alpha, repeats=args.repeats, backend=args.backend, split=args.split)
    print(json.dumps(write_report(args.output, summary, rows), ensure_ascii=False, indent=2))


if __name__ == "__main__": main()
