#!/usr/bin/env python3
"""按当前配置重新抽取特征（例如把每视频帧数从 8 提到 16）。

用途：调整 `VIDSCOPE_FRAMES` 后，无需重新导入视频即可更新特征与索引。
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.config import Settings  # noqa: E402
from backend.container import build_container  # noqa: E402
from backend.domain.models import VideoStatus  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--frames", type=int, default=None)
    args = parser.parse_args()
    settings = Settings.from_env()
    if args.frames:
        settings = settings.with_overrides(frames_per_video=args.frames)
    container = build_container(settings)
    videos = container.videos.all_ready()
    print(f"reextract {len(videos)} videos with {settings.frames_per_video} frames")
    for index, video in enumerate(videos, 1):
        path = settings.data_dir / video.rel_path
        if not path.exists():
            print(f"  missing {video.id}")
            continue
        extracted = container.media.extract(path)
        container.media.save_features(video.id, extracted)
        container.media.save_thumbnails(video.id, extracted.thumbs)
        print(f"[{index}/{len(videos)}] {video.id} {extracted.features.shape}", flush=True)
    bundle = container.index.rebuild(reason="reextract")
    print(f"index={bundle.size} version={bundle.version}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
