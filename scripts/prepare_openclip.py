"""Verify or explicitly download the project's pinned OpenCLIP checkpoint.

Startup never invokes this command. Only --download enables network access.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import time
import urllib.request
import uuid

from backend.config import Settings

REPOSITORY = "laion/CLIP-ViT-B-32-laion2B-s34B-b79K"
REVISION = "1a25a446712ba5ee05982a381eed697ef9b435cf"
FILENAME = "open_clip_model.safetensors"
EXPECTED_BYTES = 605143316
EXPECTED_SHA256 = "ac4f8c4b88af6d963118cbf40ad93176d092abbedfcb752601ae1866352656e6"
URL = f"https://huggingface.co/{REPOSITORY}/resolve/{REVISION}/{FILENAME}"
DOWNLOAD_CHUNK = 16 * 1024 * 1024


def download_into(path):
    """Bounded HTTP ranges tolerate proxies that truncate long responses."""
    with path.open("xb") as handle:
        failures, last_report = 0, 0
        while handle.tell() < EXPECTED_BYTES:
            start = handle.tell()
            end = min(EXPECTED_BYTES - 1, start + DOWNLOAD_CHUNK - 1)
            request = urllib.request.Request(
                URL + f"?download=true&vidscope_range={start}",
                headers={"User-Agent": "VidScope-model-setup/1", "Range": f"bytes={start}-{end}"},
            )
            try:
                with urllib.request.urlopen(request, timeout=45) as response:
                    span = re.fullmatch(r"bytes (\d+)-(\d+)/(\d+)", response.headers.get("Content-Range", ""))
                    if response.status != 206 or not span or tuple(map(int, span.groups())) != (start, end, EXPECTED_BYTES):
                        raise ValueError("Server returned an unexpected byte range; nothing was published")
                    received = 0
                    while received < end - start + 1:
                        block = response.read(min(1024 * 1024, end - start + 1 - received))
                        if not block: break
                        handle.write(block); received += len(block)
                    if not received: raise OSError("Download returned no bytes")
                failures = 0
                if handle.tell() - last_report >= 32 * 1024 * 1024 or handle.tell() == EXPECTED_BYTES:
                    print(f"Model download: {handle.tell() / 1024**2:.0f}/{EXPECTED_BYTES / 1024**2:.0f} MiB", flush=True)
                    last_report = handle.tell()
            except OSError:
                failures += 1
                if failures >= 3: raise
                time.sleep(failures * .5)


def verify(path):
    path = Path(path)
    if not path.is_file() or path.stat().st_size != EXPECTED_BYTES:
        raise ValueError("Checkpoint missing or size does not match the pinned OpenCLIP model")
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""): digest.update(block)
    if digest.hexdigest() != EXPECTED_SHA256:
        raise ValueError("Checkpoint SHA256 mismatch; existing file is preserved")
    return {"repository": REPOSITORY, "revision": REVISION, "filename": FILENAME,
            "bytes": EXPECTED_BYTES, "sha256": EXPECTED_SHA256, "url": URL}


def prepare(path, *, download=False):
    path = Path(path)
    if path.exists():
        return verify(path)
    if not download:
        raise FileNotFoundError("Weights are absent; use --download explicitly or provide the local file")
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".download-" + uuid.uuid4().hex + ".part")
    try:
        download_into(temporary)
        record = verify(temporary)
        if path.exists(): raise FileExistsError("Target appeared during download; it was not overwritten")
        os.replace(temporary, path)
        path.with_suffix(".source.json").write_text(json.dumps(record, indent=2), encoding="utf-8")
        return record
    finally:
        temporary.unlink(missing_ok=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--download", action="store_true")
    parser.add_argument("--output", type=Path, default=Settings.from_env().active_model_path)
    args = parser.parse_args()
    print(json.dumps(prepare(args.output, download=args.download), indent=2))
