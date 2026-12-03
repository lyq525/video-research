"""训练 Chinese-CLIP 图像特征 → 42 维概念的线性投影。

产物：data/clip/projection.npz（weights + version）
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
from backend.encoder.trainer import concept_targets, fit_ridge  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--ridge", type=float, default=1.0)
    args = parser.parse_args()

    settings = Settings.from_env()
    if not settings.clip_index_path.exists():
        print(json.dumps({"error": "clip index missing", "path": str(settings.clip_index_path)}))
        return 2
    container = build_container(settings)
    encoder = container.provider.require()
    lexicon = container.lexicon
    with np.load(settings.clip_index_path, allow_pickle=False) as data:
        ids = [str(item) for item in data["video_ids"].tolist()]
        vectors = np.asarray(data["video_vecs"], dtype=np.float32)
    position = {video_id: index for index, video_id in enumerate(ids)}
    videos = [video for video in container.videos.all_ready() if video.id in position]
    if len(videos) < 10:
        print(json.dumps({"error": "not enough labeled videos"}))
        return 2
    X = np.stack([vectors[position[video.id]] for video in videos]).astype(np.float32)
    Y = np.stack([concept_targets(lexicon, encoder.concept_ids, video.label) for video in videos]).astype(np.float32)
    weights = fit_ridge(X, Y, args.ridge).astype(np.float32)
    output = settings.data_dir / "clip" / "projection.npz"
    output.parent.mkdir(parents=True, exist_ok=True)
    tmp = output.with_suffix(".tmp.npz")
    version = time.strftime("%Y%m%d%H%M%S", time.gmtime()) + f"-{len(videos)}"
    np.savez(tmp, weights=weights, version=np.asarray([version]))
    tmp.replace(output)
    print(json.dumps({"videos": len(videos), "dim": int(weights.shape[0]), "concepts": int(weights.shape[1]), "version": version, "output": str(output)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
