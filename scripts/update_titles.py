#!/usr/bin/env python3
"""从 Mixkit 页面补齐视频的真实标题（alt 文本）。

语料抓取时只保存了 ID 作为兜底标题；本脚本回填可读标题，
让视频库与检索结果更容易理解（易用性）。
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.config import Settings  # noqa: E402
from backend.repository.db import Database  # noqa: E402
from backend.repository.videos import VideoRepository  # noqa: E402
from scripts.fetch_corpus import CONCEPTS, fetch_page  # noqa: E402

LINK = re.compile(r"/free-stock-video/([a-z0-9-]+?)-(\d{4,})/")


def main() -> int:
    manifest_path = ROOT / "data" / "corpus" / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    wanted = {record["id"] for record in manifest}
    titles: dict[str, str] = {}
    for concept, spec in CONCEPTS.items():
        ids_needed = {record["id"] for record in manifest if record["concept"] == concept}
        if not ids_needed:
            continue
        for slug in spec["slugs"]:
            html = fetch_page(slug)
            if not html:
                continue
            for match in LINK.finditer(html):
                slug, video_id = match.group(1), match.group(2)
                if video_id in ids_needed and video_id not in titles:
                    titles[video_id] = slug.replace("-", " ").strip().capitalize()
            if ids_needed.issubset(titles):
                break
        print(f"[{concept}] titles={len([i for i in ids_needed if i in titles])}/{len(ids_needed)}", flush=True)

    settings = Settings.from_env()
    repo = VideoRepository(Database(settings.db_path))
    updated = 0
    for record in manifest:
        title = titles.get(record["id"])
        if not title:
            continue
        record["title"] = title
        video_id = f"vid_{record['id']}"
        video = repo.get(video_id)
        if video and video.title != title:
            with Database(settings.db_path).session() as conn:
                conn.execute("UPDATE videos SET title=? WHERE id=?", (title[:80], video_id))
            updated += 1
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"titles found={len(titles)} db_updated={updated}")
    return 0


if __name__ == "__main__":
    sys.exit(main())