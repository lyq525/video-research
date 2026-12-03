#!/usr/bin/env python3
"""从 B 站抓取少量视频用于**本地测试**（可选工具，不参与运行时）。

合规提示
--------
- B 站视频受著作权保护。本脚本只用于课程项目的本地功能验证，
  请勿把下载内容再分发、上传到公开仓库或用于商业用途。
- 仅下载公开可访问的视频流；不绕过登录、付费、DRM 或地区限制。
- 建议优先使用自己上传的内容、已获授权的内容，或平台的公开素材。
- 产物写入 data/external/bilibili/，该目录默认被 .gitignore 忽略。

依赖：pip install yt-dlp（仅数据准备阶段需要，运行系统不需要）
用法：
    python scripts/fetch_bilibili.py --bvid BV196421G7qV --tags badminton
    python scripts/fetch_bilibili.py --keyword "羽毛球" --limit 3 --tags badminton
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

import cv2

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "external" / "bilibili"
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"


def api_json(url: str, retries: int = 3) -> dict:
    for attempt in range(retries):
        request = urllib.request.Request(url, headers={"User-Agent": UA, "Referer": "https://www.bilibili.com/"})
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                return json.load(response)
        except Exception:
            if attempt == retries - 1:
                raise
            time.sleep(2 + attempt * 3)
    return {}


def search(keyword: str, limit: int) -> list[dict]:
    url = "https://api.bilibili.com/x/web-interface/search/type?" + urllib.parse.urlencode(
        {"search_type": "video", "keyword": keyword, "page": 1}
    )
    payload = api_json(url)
    results = payload.get("data", {}).get("result") or []
    picked = []
    for item in results:
        seconds = parse_duration(item.get("duration", "0:00"))
        if seconds < 10 or seconds > 170:
            continue
        picked.append(
            {
                "bvid": item["bvid"],
                "title": clean(item.get("title", "")),
                "author": item.get("author", ""),
                "duration_s": seconds,
                "url": f"https://www.bilibili.com/video/{item['bvid']}",
            }
        )
        if len(picked) >= limit:
            break
    return picked


def parse_duration(value: str) -> int:
    try:
        parts = [int(p) for p in value.split(":")]
    except ValueError:
        return 0
    if len(parts) == 2:
        return parts[0] * 60 + parts[1]
    if len(parts) == 3:
        return parts[0] * 3600 + parts[1] * 60 + parts[2]
    return 0


def clean(value: str) -> str:
    return re.sub(r"<[^>]+>", "", html.unescape(value or "")).strip()


def metadata(bvid: str) -> dict:
    payload = api_json(f"https://api.bilibili.com/x/web-interface/view?bvid={bvid}")
    data = payload.get("data", {})
    return {
        "bvid": bvid,
        "title": data.get("title", bvid),
        "author": data.get("owner", {}).get("name", ""),
        "duration_s": data.get("duration", 0),
        "url": f"https://www.bilibili.com/video/{bvid}",
        "license_note": "仅本地测试；版权归原作者，禁止再分发",
    }


def download(bvid: str, tags: str) -> dict:
    import yt_dlp

    meta = metadata(bvid)
    target_dir = OUT / (tags or "misc")
    target_dir.mkdir(parents=True, exist_ok=True)
    safe = re.sub(r"[^\w\u4e00-\u9fff-]+", "_", meta["title"])[:40]
    target = target_dir / f"{bvid}_{safe}.mp4"
    if not target.exists():
        options = {
            # 优先 H.264：OpenCV 对 AV1/HEVC 支持不稳定；竖屏视频的 height 是长边
            "format": "bestvideo[vcodec^=avc1][height<=720]/bestvideo[vcodec^=avc1]/bestvideo[height<=720][ext=mp4]",
            "outtmpl": str(target.with_suffix(".%(ext)s")),
            "quiet": True,
            "no_warnings": True,
            "noprogress": True,
            "retries": 2,
        }
        with yt_dlp.YoutubeDL(options) as downloader:
            downloader.download([meta["url"]])
        produced = list(target_dir.glob(f"{bvid}_*"))
        if produced:
            target = produced[0]
    meta["path"] = str(target.relative_to(ROOT))
    meta["size_bytes"] = target.stat().st_size if target.exists() else 0
    meta["sha256"] = hashlib.sha256(target.read_bytes()).hexdigest() if target.exists() else ""
    cap = cv2.VideoCapture(str(target))
    meta["width"] = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
    meta["height"] = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
    fps = float(cap.get(cv2.CAP_PROP_FPS) or 0)
    frames = float(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    cap.release()
    meta["duration_s"] = round(frames / fps, 2) if fps else meta.get("duration_s", 0)
    # 兼容 scripts/import_corpus.py 的 manifest 格式
    meta["id"] = bvid
    meta["concept"] = tags
    meta["license"] = "版权归原作者；仅本地测试，禁止再分发"
    return meta


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--bvid", action="append", default=[])
    parser.add_argument("--keyword", default="")
    parser.add_argument("--limit", type=int, default=3)
    parser.add_argument("--tags", default="misc")
    args = parser.parse_args()

    targets: list[dict] = []
    if args.keyword:
        targets.extend(search(args.keyword, args.limit))
    for bvid in args.bvid:
        found = next((item for item in targets if item["bvid"] == bvid), None)
        targets.append(found or metadata(bvid))

    OUT.mkdir(parents=True, exist_ok=True)
    records = []
    for item in targets:
        print(f"[download] {item['bvid']} {item.get('title', '')[:40]}", flush=True)
        try:
            records.append(download(item["bvid"], args.tags))
        except Exception as exc:
            print(f"  failed: {type(exc).__name__}: {exc}", flush=True)

    manifest_path = OUT / "manifest.json"
    existing = []
    if manifest_path.exists():
        try:
            existing = json.loads(manifest_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            existing = []
    merged = {(r["bvid"], r.get("path")): r for r in existing}
    for record in records:
        merged[(record["bvid"], record.get("path"))] = record
    manifest_path.write_text(json.dumps(list(merged.values()), ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"done: {len(records)} clips -> {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())