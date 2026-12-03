"""在已下载的 B 站短视频上测试当前信号：视觉 / 标题 / CLIP / OCR。

不写入主库、不改索引，只做离线对照。
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.config import Settings  # noqa: E402
from backend.container import build_container  # noqa: E402
from backend.encoder.trainer import softmax_rows  # noqa: E402
from backend.services.clip import ChineseClipEncoder  # noqa: E402
from backend.services.metadata import encode_title  # noqa: E402
from backend.services.text_signals import RapidOcr  # noqa: E402

QUERIES = {
    "badminton": "打羽毛球",
    "basketball": "打篮球",
    "beach": "海边日落",
    "coffee": "咖啡",
    "yoga": "瑜伽",
}


def has_audio(path: Path) -> bool:
    try:
        import imageio_ffmpeg

        ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
        result = subprocess.run([ffmpeg, "-i", str(path)], capture_output=True, text=True, timeout=30)
        return "Audio:" in result.stderr
    except Exception:
        return False


def main() -> int:
    settings = Settings.from_env()
    container = build_container(settings)
    encoder = container.provider.require()
    clip_encoder = ChineseClipEncoder(settings)
    if not clip_encoder.available:
        print("CLIP image model missing")
        return 2
    with np.load(settings.data_dir / "clip" / "projection.npz", allow_pickle=False) as data:
        projection = np.asarray(data["weights"], dtype=np.float32)
    ocr = RapidOcr(settings)

    manifest = json.loads((ROOT / "data" / "external" / "bilibili" / "manifest.json").read_text(encoding="utf-8"))
    items = []
    for entry in manifest:
        path = ROOT / entry["path"]
        if not path.exists():
            continue
        started = time.perf_counter()
        extracted = container.media.extract(path, n_frames=6)
        visual = encoder.encode_video(extracted.features)
        images = clip_encoder.encode_images(extracted.frames[:4])
        clip_vec = images.mean(axis=0)
        clip_vec = clip_vec / max(float(np.linalg.norm(clip_vec)), 1e-8)
        clip_concept = softmax_rows((clip_vec[None, :] @ projection), 0.12)[0]
        title = encode_title(encoder, entry["title"], len(encoder.concept_ids))
        ocr_result = ocr.read(extracted.frames[:2], [float(x) for x in extracted.times[:2]])
        ocr_text = encode_title(encoder, ocr_result.text, len(encoder.concept_ids)) if len(ocr_result.text) >= 4 else np.zeros_like(visual)
        items.append(
            {
                "bvid": entry["bvid"],
                "title": entry["title"],
                "concept": entry["concept"],
                "duration_s": entry["duration_s"],
                "audio": has_audio(path),
                "visual": visual,
                "title_vec": title,
                "clip": clip_concept,
                "ocr": ocr_text,
                "ocr_text": ocr_result.text[:120],
                "elapsed_s": round(time.perf_counter() - started, 1),
            }
        )

    concepts = sorted({item["concept"] for item in items})
    configs = {
        "visual": lambda item, q: float(item["visual"] @ q),
        "title": lambda item, q: float(item["title_vec"] @ q),
        "CLIP": lambda item, q: float(item["clip"] @ q),
        "OCR": lambda item, q: float(item["ocr"] @ q),
        "visual+CLIP": lambda item, q: float(item["visual"] @ q + 0.8 * (item["clip"] @ q)),
        "visual+OCR": lambda item, q: float(item["visual"] @ q + 0.2 * (item["ocr"] @ q)),
        "visual+title": lambda item, q: float(item["visual"] @ q + 0.2 * (item["title_vec"] @ q)),
        "title+CLIP": lambda item, q: float(0.2 * (item["title_vec"] @ q) + 0.8 * (item["clip"] @ q)),
        "visual+title+CLIP": lambda item, q: float(
            item["visual"] @ q + 0.2 * (item["title_vec"] @ q) + 0.8 * (item["clip"] @ q)
        ),
        "visual+title+CLIP+OCR": lambda item, q: float(
            item["visual"] @ q + 0.2 * (item["title_vec"] @ q) + 0.8 * (item["clip"] @ q) + 0.2 * (item["ocr"] @ q)
        ),
    }
    results = {}
    for name, score_fn in configs.items():
        per_query = []
        for concept in concepts:
            query = QUERIES.get(concept)
            if not query:
                continue
            qvec = encoder.encode_query(query).vector
            if float(np.linalg.norm(qvec)) == 0:
                continue
            scores = [score_fn(item, qvec) for item in items]
            order = list(np.argsort(-np.asarray(scores)))
            relevant = {i for i, item in enumerate(items) if item["concept"] == concept}
            ranked = [items[i]["bvid"] for i in order]
            first = next((rank + 1 for rank, i in enumerate(order) if i in relevant), 999)
            per_query.append(
                {
                    "concept": concept,
                    "query": query,
                    "hit@1": 1.0 if order[0] in relevant else 0.0,
                    "recall@3": len(set(order[:3]) & relevant) / len(relevant),
                    "mrr": 1.0 / first if first < 999 else 0.0,
                    "ranked": [
                        {"bvid": items[i]["bvid"], "concept": items[i]["concept"], "score": round(scores[i], 3)}
                        for i in order
                    ],
                }
            )
        results[name] = {
            "queries": len(per_query),
            "hit@1": round(float(np.mean([row["hit@1"] for row in per_query])), 3),
            "recall@3": round(float(np.mean([row["recall@3"] for row in per_query])), 3),
            "mrr": round(float(np.mean([row["mrr"] for row in per_query])), 3),
            "per_query": per_query,
        }

    payload = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "clips": [
            {key: value for key, value in item.items() if key not in {"visual", "title_vec", "clip", "ocr"}}
            for item in items
        ],
        "configs": results,
        "note": "7 段 B 站视频；查询按概念标签判定；不写入主库。",
    }
    output = ROOT / "experiments" / "results" / "bilibili_new.json"
    output.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    lines = [
        "# B 站已下载视频：新信号对照",
        "",
        "> 7 段视频，仅本地测试；按概念标签判定，未写入主库。",
        "",
        "| 配置 | Hit@1 | Recall@3 | MRR |",
        "|---|---|---|---|",
    ]
    for name, row in results.items():
        lines.append(f"| {name} | {row['hit@1']:.3f} | {row['recall@3']:.3f} | {row['mrr']:.3f} |")
    lines += ["", "## 每段视频", "", "| 概念 | 标题 | 时长 | 有音轨 | OCR 文本（截断） |", "|---|---|---|---|---|"]
    for item in items:
        lines.append(
            f"| {item['concept']} | {item['title']} | {item['duration_s']:.0f}s | {'是' if item['audio'] else '否'} | {item['ocr_text']!r} |"
        )
    lines += ["", "## 部署配置逐查询", ""]
    for row in results["visual+title+CLIP"]["per_query"]:
        lines.append(f"### {row['concept']} / {row['query']}")
        lines.append("")
        for rank, hit in enumerate(row["ranked"], start=1):
            lines.append(f"{rank}. {hit['bvid']} · {hit['concept']} · {hit['score']}")
        lines.append("")
    (ROOT / "experiments" / "results" / "bilibili_new.md").write_text("\n".join(lines), encoding="utf-8")
    print(json.dumps({name: {k: row[k] for k in ("hit@1", "recall@3", "mrr")} for name, row in results.items()}, ensure_ascii=False, indent=2))
    print("audio", [(item["bvid"], item["audio"]) for item in items])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())