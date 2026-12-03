#!/usr/bin/env python3
"""构建演示语料：从 Mixkit 免费素材站抓取短视频（仅用于课程演示与评测）。

为什么单独做成脚本：
- 可复现性：任何人执行本脚本都能得到同一份带来源与许可证的语料清单；
- 可部署性：运行时系统完全不联网，联网只发生在一次性的数据准备阶段；
- 诚实性：manifest 记录来源、许可证、时长、分辨率与校验和，评测基于真实素材。

用法：
    python scripts/fetch_corpus.py --per-concept 6 --resolution 360
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import cv2

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "corpus" / "raw"
MANIFEST = ROOT / "data" / "corpus" / "manifest.json"
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"

# concept -> (候选页面 slug, 相关性关键词)
CONCEPTS: dict[str, dict] = {
    "badminton": {"slugs": ["badminton"], "keywords": ["badminton"]},
    "basketball": {"slugs": ["basketball"], "keywords": ["basketball"]},
    "soccer": {"slugs": ["soccer", "football"], "keywords": ["soccer", "football"]},
    "running": {"slugs": ["running", "jogging"], "keywords": ["run", "jog"]},
    "cycling": {"slugs": ["bicycle", "cycling"], "keywords": ["bicycle", "cycl", "bike"]},
    "swimming": {"slugs": ["swimming", "swimming-pool"], "keywords": ["swim", "pool"]},
    "surfing": {"slugs": ["surfing", "surf"], "keywords": ["surf"]},
    "yoga": {"slugs": ["yoga"], "keywords": ["yoga"]},
    "dancing": {"slugs": ["dance", "dancing"], "keywords": ["danc"]},
    "dog": {"slugs": ["dog"], "keywords": ["dog", "puppy"]},
    "cat": {"slugs": ["cat"], "keywords": ["cat", "kitten"]},
    "beach": {"slugs": ["beach"], "keywords": ["beach", "ocean", "sea", "wave", "sand"]},
    "mountain": {"slugs": ["mountain", "mountains"], "keywords": ["mountain", "peak", "alpine"]},
    "forest": {"slugs": ["forest", "trees"], "keywords": ["forest", "tree", "wood"]},
    "sunset": {"slugs": ["sunset"], "keywords": ["sunset", "sunrise", "dusk"]},
    "city_street": {"slugs": ["city", "street"], "keywords": ["city", "street", "urban", "downtown"]},
    "night_city": {"slugs": ["night-city", "city-night", "night"], "keywords": ["night", "neon", "city"]},
    "cooking": {"slugs": ["cooking", "chef", "kitchen"], "keywords": ["cook", "chef", "kitchen", "food"]},
    "coffee": {"slugs": ["coffee", "cafe"], "keywords": ["coffee", "cafe", "barista", "latte"]},
    "office": {"slugs": ["office", "business"], "keywords": ["office", "laptop", "desk", "work", "meeting"]},
    "train": {"slugs": ["train", "railway"], "keywords": ["train", "rail", "subway"]},
    "car_highway": {"slugs": ["car", "highway"], "keywords": ["car", "highway", "road", "traffic", "driv"]},
    "flowers": {"slugs": ["flowers", "flower"], "keywords": ["flower", "bloom", "garden", "rose"]},
    "snow": {"slugs": ["snow", "winter"], "keywords": ["snow", "winter"]},
    "rain": {"slugs": ["rain"], "keywords": ["rain", "umbrella"]},
    "concert": {"slugs": ["concert", "music"], "keywords": ["concert", "stage", "band", "music"]},
    "fireworks": {"slugs": ["fireworks"], "keywords": ["firework", "celebration"]},
    "street_food": {"slugs": ["street-food", "food"], "keywords": ["street food", "market", "food", "stall"]},
}

VIDEO_RE = re.compile(
    r'<video[^>]*src="(https://assets\.mixkit\.co/videos/(\d+)/\2-(\d+)\.mp4)"[^>]*>(.*?)</video>',
    re.S,
)
ALT_RE = re.compile(r'alt="([^"]{4,140})"')


def curl(url: str, *, timeout: int = 20, output: Path | None = None) -> bytes | None:
    """用系统 curl 抓取：超时可控、失败可判定，避免 urllib 半开连接长时间挂起。"""
    args = ["curl", "-fsSL", "--max-time", str(timeout), "--retry", "1", "-A", UA, "-e", "https://mixkit.co/", url]
    if output is not None:
        args[1:1] = ["-o", str(output)]
    try:
        proc = subprocess.run(args, capture_output=True, timeout=timeout + 8)
    except subprocess.TimeoutExpired:
        return None
    if proc.returncode != 0:
        return None
    return proc.stdout if output is None else b""


def fetch_page(slug: str) -> str | None:
    url = f"https://mixkit.co/free-stock-video/{slug}/"
    data = curl(url, timeout=18)
    return data.decode("utf-8", "ignore") if data else None


def parse_candidates(html: str, keywords: list[str]) -> list[dict]:
    found: dict[str, dict] = {}
    for match in VIDEO_RE.finditer(html):
        video_url, video_id, resolution, inner = match.groups()
        alt_match = ALT_RE.search(inner)
        title = (alt_match.group(1) if alt_match else "").strip()
        haystack = (title + " " + video_url).lower()
        relevant = any(keyword in haystack for keyword in keywords)
        if video_id in found:
            continue
        found[video_id] = {
            "id": video_id,
            "title": title or f"mixkit-{video_id}",
            "video_url": video_url,
            "relevant": relevant,
        }
    # 相关片段优先，其余作为兜底
    values = list(found.values())
    values.sort(key=lambda item: (not item["relevant"], item["id"]))
    return values


def download(concept: str, candidate: dict, resolution: int, min_seconds: float) -> dict | None:
    target_dir = RAW / concept
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / f"{candidate['id']}.mp4"
    url = candidate["video_url"].replace("-360.mp4", f"-{resolution}.mp4")
    if not target.exists():
        partial = target.with_suffix(".part")
        if curl(url, timeout=30, output=partial) is None:
            partial.unlink(missing_ok=True)
            print(f"  x download failed {concept}/{candidate['id']}", flush=True)
            return None
        if not partial.exists() or partial.stat().st_size < 120_000:
            partial.unlink(missing_ok=True)
            return None
        partial.replace(target)
    cap = cv2.VideoCapture(str(target))
    if not cap.isOpened():
        target.unlink(missing_ok=True)
        cap.release()
        return None
    frames = cap.get(cv2.CAP_PROP_FRAME_COUNT)
    fps = cap.get(cv2.CAP_PROP_FPS) or 0
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    ok, _ = cap.read()
    cap.release()
    duration = frames / fps if fps else 0
    if not ok or duration < min_seconds or width == 0:
        target.unlink(missing_ok=True)
        return None
    digest = hashlib.sha256(target.read_bytes()).hexdigest()
    return {
        "id": candidate["id"],
        "concept": concept,
        "title": candidate["title"],
        "path": str(target.relative_to(ROOT)),
        "source": f"https://mixkit.co/free-stock-video/{concept}/",
        "license": "Mixkit License (free for course/demo use)",
        "duration_s": round(duration, 2),
        "width": width,
        "height": height,
        "size_bytes": target.stat().st_size,
        "sha256": digest,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--per-concept", type=int, default=6)
    parser.add_argument("--resolution", type=int, default=360, choices=[360, 720, 1080])
    parser.add_argument("--min-seconds", type=float, default=2.0)
    parser.add_argument("--only", nargs="*", default=None)
    args = parser.parse_args()

    concepts = {k: v for k, v in CONCEPTS.items() if not args.only or k in args.only}
    MANIFEST.parent.mkdir(parents=True, exist_ok=True)
    existing: list[dict] = []
    if MANIFEST.exists():
        try:
            existing = json.loads(MANIFEST.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            existing = []
    records: dict[tuple[str, str], dict] = {(r["concept"], r["id"]): r for r in existing}

    pool_jobs: list[tuple[str, dict]] = []
    for concept, spec in concepts.items():
        candidates: list[dict] = []
        for slug in spec["slugs"]:
            html = fetch_page(slug)
            if not html:
                continue
            candidates.extend(parse_candidates(html, spec["keywords"]))
            if len(candidates) >= args.per_concept * 3:
                break
        seen: set[str] = set()
        chosen = []
        for candidate in candidates:
            if candidate["id"] in seen:
                continue
            seen.add(candidate["id"])
            chosen.append(candidate)
            if len(chosen) >= args.per_concept:
                break
        print(f"[{concept}] candidates={len(candidates)} chosen={len(chosen)}", flush=True)
        for candidate in chosen:
            pool_jobs.append((concept, candidate))

    with ThreadPoolExecutor(max_workers=6) as pool:
        futures = {
            pool.submit(download, concept, candidate, args.resolution, args.min_seconds): (concept, candidate)
            for concept, candidate in pool_jobs
        }
        for future in as_completed(futures):
            concept, candidate = futures[future]
            try:
                record = future.result()
            except Exception as exc:  # 网络波动不应中断整体
                print(f"  ! {concept}/{candidate['id']}: {exc}", flush=True)
                continue
            if record:
                records[(concept, record["id"])] = record
                print(f"  + {concept}/{record['id']} {record['duration_s']}s {record['size_bytes'] // 1024}KB", flush=True)

    ordered = sorted(records.values(), key=lambda r: (r["concept"], r["id"]))
    MANIFEST.write_text(json.dumps(ordered, ensure_ascii=False, indent=2), encoding="utf-8")
    by_concept: dict[str, list[dict]] = {}
    for record in ordered:
        by_concept.setdefault(record["concept"], []).append(record)
    lines = ["# 演示语料（Mixkit）", "", "用于课程演示与评测的真实短视频素材，来源与许可证逐条记录在 manifest.json。", ""]
    for concept in sorted(by_concept):
        lines.append(f"- **{concept}**: {len(by_concept[concept])} 段")
    lines += ["", f"总计 {len(ordered)} 段，{sum(r['size_bytes'] for r in ordered) / 1024 / 1024:.1f} MB", ""]
    (MANIFEST.parent / "CORPUS.md").write_text("\n".join(lines), encoding="utf-8")
    print(f"done: {len(ordered)} clips, {sum(r['size_bytes'] for r in ordered)/1024/1024:.1f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())