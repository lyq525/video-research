"""Verify pinned local OPUS-MT files; only --download enables network access."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import re
import time
import urllib.request
import uuid

from backend.config import Settings
from backend.encoder.translation import FILES, REPOSITORY, REVISION, UPSTREAM, verify_model


def download_file(path, name, size):
    """Download bounded ranges, optionally continuing a setup-owned partial."""
    url = f"https://huggingface.co/{REPOSITORY}/resolve/{REVISION}/{name}"
    offset = path.stat().st_size if path.exists() else 0
    if offset > size:
        raise ValueError("Partial download is larger than the expected file")

    def fetch(start):
        end = min(size - 1, start + 4 * 1024 * 1024 - 1)
        for failures in range(5):
            request = urllib.request.Request(url + f"?download=true&range={start}&try={failures}",
                headers={"User-Agent": "VidScope-model-setup/1", "Range": f"bytes={start}-{end}"})
            try:
                with urllib.request.urlopen(request, timeout=25) as response:
                    span = re.fullmatch(r"bytes (\d+)-(\d+)/(\d+)", response.headers.get("Content-Range", ""))
                    if response.status == 206:
                        if not span or tuple(map(int, span.groups())) != (start, end, size):
                            raise ValueError("Unexpected download byte range")
                    elif response.status != 200 or start != 0 or end != size - 1:
                        raise ValueError("Server did not honor the requested byte range")
                    data = response.read(end - start + 1)
                    if len(data) != end - start + 1:
                        raise OSError("Truncated model download")
                    return data
            except OSError:
                if failures == 4:
                    raise
                time.sleep(.3 * (failures + 1))

    # Four requests at a time hide connection overhead; batches cap memory at
    # 16 MiB. Ordered writes retain a resumable prefix; checksum before publish.
    starts = list(range(offset, size, 4 * 1024 * 1024))
    with path.open("ab" if offset else "xb") as handle, ThreadPoolExecutor(4) as pool:
        for batch in range(0, len(starts), 4):
            for data in pool.map(fetch, starts[batch:batch + 4]):
                handle.write(data)
                handle.flush()
                if name == "model.bin":
                    print(f"OPUS-MT: {handle.tell() / 1024**2:.0f}/{size / 1024**2:.0f} MiB", flush=True)


def prepare(path: Path, *, download=False):
    path = Path(path).resolve()
    if path.exists():
        verify_model(path)
        return {"path": str(path), "verified": True, "downloaded": False}
    if not download:
        raise FileNotFoundError("Local translation model missing; use --download explicitly")
    path.parent.mkdir(parents=True, exist_ok=True)
    staging = path.with_name(path.name + ".download-" + uuid.uuid4().hex)
    staging.mkdir()
    try:
        for name, (size, _) in FILES.items():
            download_file(staging / name, name, size)
        verify_model(staging)
        source = {"repository": REPOSITORY, "revision": REVISION, "upstream": UPSTREAM,
                  "upstream_license": "CC-BY-4.0", "files": FILES}
        (staging / "source.json").write_text(json.dumps(source, indent=2), encoding="utf-8")
        if path.exists():
            raise FileExistsError("Target appeared during download; it was preserved")
        staging.rename(path)
        return {"path": str(path), "verified": True, "downloaded": True}
    finally:
        # Delete only known files in this invocation's staging directory.
        if staging.exists():
            for name in (*FILES, "source.json"):
                (staging / name).unlink(missing_ok=True)
            staging.rmdir()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--download", action="store_true")
    parser.add_argument("--output", type=Path, default=Settings.from_env().translation_path)
    args = parser.parse_args()
    print(json.dumps(prepare(args.output, download=args.download), indent=2))
