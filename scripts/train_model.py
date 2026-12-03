#!/usr/bin/env python3
"""训练本地双编码器（PCA + 概念岭回归 + 字符 n-gram 文本投影）。

不加载任何外部模型权重。训练与评测共用 `backend.encoder.trainer` 中的同一套数学，
避免"脚本里一份实现、服务里另一份实现"的漂移。
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.config import Settings  # noqa: E402
from backend.encoder.text import Lexicon, TextModel  # noqa: E402
from backend.encoder.trainer import (  # noqa: E402
    concept_targets,
    fit_pca,
    fit_ridge,
    softmax_rows,
    train,
    video_embedding,
)
from backend.repository.db import Database  # noqa: E402
from backend.repository.videos import VideoRepository  # noqa: E402


def load_items(settings: Settings, lexicon: Lexicon):
    videos = VideoRepository(Database(settings.db_path))
    items = []
    for video in videos.all_ready():
        if not video.label:
            continue
        path = settings.features_dir / f"{video.id}.npz"
        if not path.exists():
            print(f"skip {video.id}: features missing")
            continue
        with np.load(path, allow_pickle=False) as data:
            frames = np.asarray(data["frames"], dtype=np.float32)
        if frames.size:
            items.append((video.id, video.label, frames))
    return items


def cross_validate(items, lexicon: Lexicon, pca_dim: int) -> dict:
    """留一交叉验证：每次留出一段视频，用其余视频训练后预测它的主概念。

    PCA 在全部帧上无监督拟合（不读取标签），因此只带入了极弱的乐观偏差；
    这一点在报告中明确说明。
    """
    concept_ids = lexicon.concept_ids
    frames = np.concatenate([item[2] for item in items], axis=0)
    mean, components = fit_pca(frames, pca_dim)
    X = np.stack([video_embedding(item[2], mean, components) for item in items]).astype(np.float32)
    Y = np.stack([concept_targets(lexicon, concept_ids, item[1]) for item in items]).astype(np.float32)
    index = {cid: i for i, cid in enumerate(concept_ids)}
    top1 = top5 = 0
    for row in range(len(items)):
        keep = np.arange(len(items)) != row
        weights = fit_ridge(X[keep], Y[keep], 1.0)
        scores = X[row] @ weights
        order = np.argsort(-scores)[:5]
        target = index.get(items[row][1], -1)
        if target in order:
            top5 += 1
        if order[0] == target:
            top1 += 1
    return {"top1": round(top1 / max(1, len(items)), 4), "top5": round(top5 / max(1, len(items)), 4)}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--temperature", type=float, default=0.12)
    parser.add_argument("--cv", action="store_true", help="执行留一交叉验证并写出报告")
    parser.add_argument("--pca", type=int, default=128)
    args = parser.parse_args()

    settings = Settings.from_env()
    lexicon = Lexicon(settings.lexicon_path)
    items = load_items(settings, lexicon)
    if len(items) < 4:
        print(f"not enough labeled videos: {len(items)}")
        return 1

    encoder = train(items, lexicon, pca_dim=args.pca)

    pairs = [(text, concept_targets(lexicon, lexicon.concept_ids, ids[0]))
             for text, ids in lexicon.template_queries()]
    text_model = TextModel.train(pairs, dim=1 << 14, ridge=1.0)

    cv = {"top1": None, "top5": None}
    if args.cv:
        cv = cross_validate(items, lexicon, args.pca)

    stamp = time.strftime("%Y%m%d-%H%M%S")
    version = f"local-{stamp}-{len(items)}"
    settings.model_path.parent.mkdir(parents=True, exist_ok=True)
    np.savez(
        settings.model_path,
        pca_mean=encoder.mean,
        pca_components=encoder.components,
        w_video=encoder.w_video,
        w_frame=encoder.w_frame,
        text_weights=text_model.weights,
        text_dim=np.asarray([text_model.encoder.dim]),
        concept_ids=np.asarray(encoder.concept_ids, dtype=str),
        version=np.asarray([version]),
        trained_at=np.asarray([time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())]),
        n_videos=np.asarray([len(items)]),
        train_top1=np.asarray([encoder.train_top1]),
        train_top5=np.asarray([encoder.train_top5]),
        notes=np.asarray([f"pca={encoder.pca_dim} cv={cv}"]),
    )
    meta = {
        "version": version,
        "videos": len(items),
        "concepts": len(encoder.concept_ids),
        "pca_dim": encoder.pca_dim,
        "feature_dim": encoder.feature_dim,
        "train_top1": round(encoder.train_top1, 4),
        "train_top5": round(encoder.train_top5, 4),
        "cv": cv,
        "model_bytes": settings.model_path.stat().st_size,
        "model_path": str(settings.model_path),
    }
    results = ROOT / "experiments" / "results"
    results.mkdir(parents=True, exist_ok=True)
    (results / "train_meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    (results / "train_cv.json").write_text(
        json.dumps({"videos": len(items), "concepts": len(encoder.concept_ids),
                    "cv": cv, "train": {"top1": meta["train_top1"], "top5": meta["train_top5"]}},
                   ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(json.dumps(meta, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
