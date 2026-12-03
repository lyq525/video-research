"""下载可选的 OCR/ASR/CLIP 模型（本机离线运行需要）。

用法：
    python scripts/fetch_optional_models.py --all
    python scripts/fetch_optional_models.py --clip
    python scripts/fetch_optional_models.py --asr

所有文件放在 data/models/；不提交到 git。
"""

from __future__ import annotations

import argparse
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODELS = ROOT / "data" / "models"

CLIP_FILES = [
    ("cn_clip_vision.onnx", "https://hf-mirror.com/felixdu/chinese-clip-vit-base-patch16-onnx/resolve/main/cn_clip_vision.onnx", 345_839_119),
    ("clip_vocab.txt", "https://hf-mirror.com/OFA-Sys/chinese-clip-vit-base-patch16/resolve/main/vocab.txt", 109_540),
    ("clip_config.json", "https://hf-mirror.com/OFA-Sys/chinese-clip-vit-base-patch16/resolve/main/config.json", None),
    ("clip_preprocess.json", "https://hf-mirror.com/OFA-Sys/chinese-clip-vit-base-patch16/resolve/main/preprocessor_config.json", None),
]
ASR_FILE = (
    "vosk-model-small-cn-0.22.zip",
    "https://alphacephei.com/vosk/models/vosk-model-small-cn-0.22.zip",
    43_898_754,
)


def download(name: str, url: str, expected: int | None) -> None:
    target = MODELS / name
    if target.exists() and (expected is None or target.stat().st_size == expected):
        print(f"skip {name} ({target.stat().st_size} bytes)")
        return
    MODELS.mkdir(parents=True, exist_ok=True)
    temp = target.with_suffix(target.suffix + ".part")
    print(f"download {name} ...")
    with urllib.request.urlopen(url, timeout=60) as response, temp.open("wb") as handle:
        total = int(response.headers.get("Content-Length") or 0)
        done = 0
        while True:
            chunk = response.read(1024 * 1024)
            if not chunk:
                break
            handle.write(chunk)
            done += len(chunk)
            if total:
                print(f"  {done * 100 // total}%", end="\r")
    if expected is not None and temp.stat().st_size != expected:
        raise RuntimeError(f"{name} size mismatch: {temp.stat().st_size} != {expected}")
    temp.replace(target)
    print(f"\ndone {name}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--clip", action="store_true")
    parser.add_argument("--asr", action="store_true")
    parser.add_argument("--all", action="store_true")
    args = parser.parse_args()
    if not (args.clip or args.asr or args.all):
        parser.print_help()
        return 1
    if args.all or args.clip:
        for name, url, size in CLIP_FILES:
            download(name, url, size)
        projection = ROOT / "data" / "clip" / "projection.npz"
        index = ROOT / "data" / "clip" / "index.npz"
        if not index.exists():
            print("next: python scripts/build_clip_index.py --frames 4")
        if not projection.exists():
            print("next: python scripts/train_clip_projection.py")
    if args.all or args.asr:
        name, url, size = ASR_FILE
        download(name, url, size)
        target = MODELS / "vosk-model-small-cn-0.22"
        if not target.exists():
            with zipfile.ZipFile(MODELS / name) as archive:
                archive.extractall(MODELS)
            print(f"unzipped {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())