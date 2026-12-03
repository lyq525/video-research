"""可注入时钟——可测试性战术：限制不确定性，使超时/限流/重试可被确定性测试。"""

from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Protocol


class Clock(Protocol):
    def now(self) -> float: ...

    def now_iso(self) -> str: ...


class SystemClock:
    def now(self) -> float:
        return time.monotonic()

    def now_iso(self) -> str:
        return datetime.now(timezone.utc).isoformat(timespec="seconds")


class FrozenClock:
    """测试替身：手动推进时间。"""

    def __init__(self, start: float = 1000.0) -> None:
        self._now = start

    def advance(self, seconds: float) -> None:
        self._now += seconds

    def now(self) -> float:
        return self._now

    def now_iso(self) -> str:
        return datetime.fromtimestamp(self._now, tz=timezone.utc).isoformat(timespec="seconds")


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")
