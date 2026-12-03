"""离线构建 Chinese-CLIP 向量索引。

用法：
    python scripts/build_clip_index.py --frames 4
    python scripts/build_clip_index.py --limit 20 --frames 4

产物：data/clip/index.npz
    video_ids, video_vecs (N,512), frame_vecs (N,T,512), frame_times (N,T), version
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.config import Settings  # noqa: E402
from backend.container import build_container  # noqa: E402
from backend.domain.models import VideoStatus  # noqa: E402
from backend.services.clip import ChineseClipEncoder  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--frames", type=int, default=4)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--output", default="")
    args = parser.parse_args()

    settings = Settings.from_env()
    container = build_container(settings)
    encoder = ChineseClipEncoder(settings)
    if not encoder.available:
        print(json.dumps({"error": "chinese-clip onnx models not found", "dir": str(settings.models_dir)}))
        return 2

    videos = list(container.videos.all_ready())
    if args.limit:
        videos = videos[: args.limit]
    if not videos:
        print(json.dumps({"error": "no ready videos"}))
        return 2

    ids: list[str] = []
    video_vecs: list[np.ndarray] = []
    frame_vecs: list[np.ndarray] = []
    frame_times: list[np.ndarray] = []
    dim = 512
    started = time.perf_counter()
    for index, video in enumerate(videos, start=1):
        path = settings.data_dir / video.rel_path
        if not path.exists():
            continue
        try:
            extracted = container.media.extract(path, n_frames=args.frames)
            vectors = encoder.encode_images(extracted.frames)
            if vectors.shape[0] == 0:
                continue
            mean = vectors.mean(axis=0)
            mean = mean / max(float(np.linalg.norm(mean)), 1e-8)
            padded = np.zeros((args.frames, dim), dtype=np.float32)
            padded[: min(args.frames, vectors.shape[0])] = vectors[: args.frames]
            times = np.zeros((args.frames,), dtype=np.float32)
            times[: min(args.frames, len(extracted.times))] = extracted.times[: args.frames]
            ids.append(video.id)
            video_vecs.append(mean.astype(np.float32))
            frame_vecs.append(padded)
            frame_times.append(times)
        except Exception as exc:
            print(f"skip {video.id}: {type(exc).__name__}: {exc}", file=sys.stderr)
        if index % 5 == 0 or index == len(videos):
            elapsed = time.perf_counter() - started
            print(f"{index}/{len(videos)} elapsed={elapsed:.1f}s", flush=True)

    if not ids:
        print(json.dumps({"error": "no vectors built"}))
        return 2
    output = Path(args.output) if args.output else settings.clip_index_path
    output.parent.mkdir(parents=True, exist_ok=True)
    version = time.strftime("%Y%m%d%H%M%S", time.gmtime()) + f"-{len(ids)}"
    tmp = output.with_suffix(".tmp.npz")
    np.savez(
        tmp,
        video_ids=np.asarray(ids),
        video_vecs=np.stack(video_vecs).astype(np.float32),
        frame_vecs=np.stack(frame_vecs).astype(np.float32),
        frame_times=np.stack(frame_times).astype(np.float32),
        version=np.asarray([version]),
    )
    tmp.replace(output)
    payload = {
        "videos": len(ids),
        "dim": dim,
        "frames": args.frames,
        "version": version,
        "output": str(output),
        "elapsed_s": round(time.perf_counter() - started, 1),
    }
    print(json.dumps(payload, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())