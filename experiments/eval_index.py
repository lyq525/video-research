"""Exact NumPy Top-K vs real FAISS FlatIP on synthetic unit vectors."""
from __future__ import annotations
import argparse
import time
import numpy as np
from backend.services.reranker import normalize_vectors
from .common import timings, write_report


def numpy_top_k(vectors, query, k):
    scores = vectors @ query
    return np.argsort(-scores, kind="stable")[:min(k, len(vectors))]


def benchmark(sizes=(100, 1000, 10000), dim=512, repeats=20, k=20, measure_memory=False):
    if not sizes or min(sizes) < 1 or min(dim, repeats, k) < 1 or max(sizes) * dim > 100_000_000:
        raise ValueError("invalid or excessive benchmark dimensions")
    try:
        import faiss
    except ImportError:
        faiss = None
    rng = np.random.default_rng(42)
    rows = []
    for n in sizes:
        vectors, query = normalize_vectors(rng.normal(size=(n, dim))), normalize_vectors(rng.normal(size=dim))
        implementations = {"numpy": lambda: numpy_top_k(vectors, query, k)}
        if faiss is not None:
            index = faiss.IndexFlatIP(dim); index.add(vectors)
            implementations["faiss"] = lambda: index.search(query[None], min(k, n))[1][0]
            expected, actual = implementations["numpy"](), implementations["faiss"]()
            if set(expected) != set(actual):
                raise AssertionError("NumPy/FAISS Top-K disagree; do not publish timing as a fair comparison")
        for backend, search in implementations.items():
            search()  # warm-up outside measurements
            for repetition in range(repeats):
                start = time.perf_counter(); search()
                rows.append({"backend": backend, "vectors": n, "dim": dim, "k": min(k, n),
                             "repetition": repetition, "elapsed_ms": (time.perf_counter() - start) * 1000,
                             "vector_bytes": vectors.nbytes})
    groups = {f"{backend}/{n}": timings([r["elapsed_ms"] for r in rows if r["backend"] == backend and r["vectors"] == n])
              for backend in {r["backend"] for r in rows} for n in sizes}
    memory = {}
    if measure_memory:
        from .peak_memory import measure
        for backend in sorted({row["backend"] for row in rows}):
            for n in sizes:
                memory[f"{backend}/{n}"] = measure(backend, n, dim)
        for row in rows:
            row["process_peak_bytes"] = memory[f"{row['backend']}/{row['vectors']}"]["process_peak_bytes"]
    return {"experiment": "index", "synthetic": True, "faiss_available": faiss is not None,
            "peak_memory": memory,
            "faiss_skip_reason": "not installed; no packages installed automatically" if faiss is None else "",
            "results": groups, "notes": ["Both implementations include exact Top-K selection; no encoding or index build in query latency.",
            "vector_bytes is raw vector storage, not peak process RAM; no semantic accuracy claim.",
            "Optional process_peak_bytes uses a fresh process per case, including Python/libraries, random generation, normalization, index build and one query; it is not index-only memory.",
            "Memory subprocesses limit BLAS/OpenMP to one thread; query timing is a separate measurement in the parent process."]}, rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True)
    parser.add_argument("--sizes", type=int, nargs="+", default=[100, 1000, 10000])
    parser.add_argument("--repeats", type=int, default=20)
    parser.add_argument("--dim", type=int, default=512)
    parser.add_argument("--memory", action="store_true", help="measure peak resident memory in a fresh process per case")
    args = parser.parse_args()
    summary, rows = benchmark(args.sizes, args.dim, args.repeats, measure_memory=args.memory)
    print(write_report(args.output, summary, rows))
