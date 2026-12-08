"""Fresh-process memory measurement; no new packages, models or downloads."""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys


def process_peak_bytes():
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes
        # https://learn.microsoft.com/en-us/windows/win32/api/psapi/ns-psapi-process_memory_counters
        class Counters(ctypes.Structure):
            _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD)] + [
                (name, ctypes.c_size_t) for name in (
                    "PeakWorkingSetSize", "WorkingSetSize", "QuotaPeakPagedPoolUsage", "QuotaPagedPoolUsage",
                    "QuotaPeakNonPagedPoolUsage", "QuotaNonPagedPoolUsage", "PagefileUsage", "PeakPagefileUsage")]
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        psapi = ctypes.WinDLL("psapi", use_last_error=True)
        kernel.GetCurrentProcess.restype = wintypes.HANDLE
        psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
        psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
        counters = Counters(); counters.cb = ctypes.sizeof(counters)
        if not psapi.GetProcessMemoryInfo(kernel.GetCurrentProcess(), ctypes.byref(counters), counters.cb):
            raise ctypes.WinError(ctypes.get_last_error())
        return int(counters.PeakWorkingSetSize), "Windows PeakWorkingSetSize"
    if sys.platform.startswith("linux") or sys.platform == "darwin":
        import resource
        value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return int(value * (1 if sys.platform == "darwin" else 1024)), "ru_maxrss"
    raise OSError("Peak memory counter not supported on this platform")


def measure(backend, size, dim):
    if backend not in {"numpy", "faiss"} or min(size, dim) < 1 or size * dim > 100_000_000:
        raise ValueError("Invalid memory benchmark case")
    environment = os.environ.copy()
    environment.update(OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1")
    result = subprocess.run(
        [sys.executable, "-m", "experiments.peak_memory", "--backend", backend, "--size", str(size), "--dim", str(dim)],
        cwd=Path(__file__).resolve().parent.parent, env=environment,
        capture_output=True, text=True, check=True, timeout=60,
    )
    return json.loads(result.stdout)


def worker(backend, size, dim):
    import numpy as np
    from backend.services.reranker import normalize_vectors
    from .eval_index import numpy_top_k
    rng = np.random.default_rng(42)
    vectors = normalize_vectors(rng.normal(size=(size, dim)))
    query = normalize_vectors(rng.normal(size=dim))
    if backend == "faiss":
        import faiss
        index = faiss.IndexFlatIP(dim); index.add(vectors)
        index.search(query[None], min(20, size))
    else:
        numpy_top_k(vectors, query, 20)
    peak, counter = process_peak_bytes()
    return {"process_peak_bytes": peak, "counter": counter, "vector_bytes": vectors.nbytes}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend", choices=["numpy", "faiss"], required=True)
    parser.add_argument("--size", type=int, required=True)
    parser.add_argument("--dim", type=int, default=512)
    args = parser.parse_args()
    if min(args.size, args.dim) < 1 or args.size * args.dim > 100_000_000: parser.error("invalid dimensions")
    print(json.dumps(worker(args.backend, args.size, args.dim)))
