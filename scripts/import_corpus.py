#!/usr/bin/env python3
"""把演示语料批量导入系统（离线批处理路径）。

与上传接口共用同一个 IngestService，因此抽帧、特征、缩略图、索引更新、
错误重试逻辑与线上完全一致——这是"可测试性"的直接体现。
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
from pathlib import Path

import cv2

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.config import Settings  # noqa: E402
from backend.container import build_container  # noqa: E402
from backend.domain.models import Job, JobKind, JobStatus, VideoStatus  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", default=str(ROOT / "data" / "corpus" / "manifest.json"))
    parser.add_argument("--reset", action="store_true", help="清空已有视频记录后重新导入")
    args = parser.parse_args()

    settings = Settings.from_env()
    container = build_container(settings)
    manifest = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
    print(f"manifest: {len(manifest)} clips")

    if args.reset:
        for video in container.videos.list(page_size=1000)[0]:
            source = (settings.data_dir / video.rel_path)
            source.unlink(missing_ok=True)
            container.media.remove_artifacts(video.id)
            container.videos.delete(video.id)
        print("reset: database cleared")

    imported = skipped = failed = 0
    durations: list[float] = []
    for index, record in enumerate(manifest, start=1):
        source = ROOT / record["path"]
        if not source.exists():
            print(f"[{index}] missing {source}")
            failed += 1
            continue
        existing = container.videos.get_by_sha(record["sha256"])
        if existing is not None or container.videos.get(f"vid_{record['id']}") is not None:
            skipped += 1
            continue
        concept = record["concept"]
        dest = settings.videos_dir / f"{concept}-{record['id']}{source.suffix}"
        if not dest.exists():
            shutil.copy2(source, dest)
        probe = cv2.VideoCapture(str(source))
        fps = float(probe.get(cv2.CAP_PROP_FPS) or 25.0)
        probe.release()
        video = container.videos.create(
            video_id=f"vid_{record['id']}",
            title=record.get("title") or f"{concept} {record['id']}",
            original_name=source.name,
            rel_path=str(Path("videos") / dest.name),
            sha256=record["sha256"],
            size_bytes=record["size_bytes"],
            duration_s=record["duration_s"],
            width=record["width"],
            height=record["height"],
            fps=fps,
            status=VideoStatus.QUEUED,
            label=concept,
        )
        job = Job(
            id=f"job_import_{record['id']}",
            kind=JobKind.INGEST,
            video_id=video.id,
            status=JobStatus.RUNNING,
        )
        try:
            started = time.perf_counter()
            container.ingest.process(job, lambda progress: None, lambda: False, rebuild_index=False)
            durations.append((time.perf_counter() - started) * 1000)
            imported += 1
            print(f"[{index}/{len(manifest)}] {concept}/{record['id']} ok")
        except Exception as exc:
            failed += 1
            print(f"[{index}/{len(manifest)}] {concept}/{record['id']} FAILED: {exc}")

    bundle = container.index.rebuild(reason="corpus-import")
    if durations:
        import numpy as np

        results = ROOT / "experiments" / "results"
        results.mkdir(parents=True, exist_ok=True)
        payload = {
            "videos": len(durations),
            "mean_ms": round(float(np.mean(durations)), 1),
            "p50_ms": round(float(np.percentile(durations, 50)), 1),
            "p95_ms": round(float(np.percentile(durations, 95)), 1),
            "max_ms": round(float(np.max(durations)), 1),
            "frames_per_video": settings.frames_per_video,
        }
        (results / "ingest.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(payload, ensure_ascii=False))
    print(f"done: imported={imported} skipped={skipped} failed={failed} index={bundle.size}")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())