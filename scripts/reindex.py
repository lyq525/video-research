#!/usr/bin/env python3
"""在模型更新后重建向量索引。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.config import Settings  # noqa: E402
from backend.container import build_container  # noqa: E402


def main() -> int:
    container = build_container(Settings.from_env())
    bundle = container.index.rebuild(reason="cli")
    print(json.dumps({"videos": bundle.size, "version": bundle.version, "dim": bundle.dim}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
