"""极简指标注册表（零第三方依赖）。

提供 /metrics 的 Prometheus 文本格式，支撑：
- 性能：检索 P50/P95、队列长度、缓存命中率
- 能源效率：每次检索消耗的 CPU 秒（能耗代理指标）
- 可用性：失败计数、健康检查次数
"""

from __future__ import annotations

import math
import threading
import time
from collections import defaultdict
from typing import Iterable

_LOCK = threading.Lock()


class Metrics:
    def __init__(self) -> None:
        self._counters: dict[str, float] = defaultdict(float)
        self._histograms: dict[str, list[float]] = defaultdict(list)
        self._gauges: dict[str, float] = {}
        self._started = time.time()

    def incr(self, name: str, value: float = 1.0) -> None:
        with _LOCK:
            self._counters[name] += value

    def observe(self, name: str, value: float) -> None:
        with _LOCK:
            bucket = self._histograms[name]
            bucket.append(float(value))
            if len(bucket) > 5000:
                del bucket[: len(bucket) - 5000]

    def gauge(self, name: str, value: float) -> None:
        with _LOCK:
            self._gauges[name] = float(value)

    def counter_value(self, name: str) -> float:
        with _LOCK:
            return self._counters.get(name, 0.0)

    def histogram_snapshot(self, name: str) -> dict[str, float]:
        with _LOCK:
            values = sorted(self._histograms.get(name, []))
        if not values:
            return {"count": 0, "mean": 0.0, "p50": 0.0, "p95": 0.0, "p99": 0.0, "max": 0.0}
        return {
            "count": len(values),
            "mean": sum(values) / len(values),
            "p50": _quantile(values, 0.50),
            "p95": _quantile(values, 0.95),
            "p99": _quantile(values, 0.99),
            "max": values[-1],
        }

    def snapshot(self) -> dict:
        with _LOCK:
            counters = dict(self._counters)
            gauges = dict(self._gauges)
            hist_names = list(self._histograms)
        return {
            "uptime_s": round(time.time() - self._started, 1),
            "counters": counters,
            "gauges": gauges,
            "histograms": {name: self.histogram_snapshot(name) for name in hist_names},
        }

    def prometheus(self) -> str:
        lines: list[str] = []
        with _LOCK:
            counters = dict(self._counters)
            gauges = dict(self._gauges)
            hist = {k: list(v) for k, v in self._histograms.items()}
        for name, value in sorted(counters.items()):
            lines.append(f"# TYPE vids_{name} counter")
            lines.append(f"vids_{name} {value}")
        for name, value in sorted(gauges.items()):
            lines.append(f"# TYPE vids_{name} gauge")
            lines.append(f"vids_{name} {value}")
        for name, values in sorted(hist.items()):
            if not values:
                continue
            vals = sorted(values)
            lines.append(f"# TYPE vids_{name}_seconds summary")
            lines.append(f'vids_{name}_seconds{{quantile="0.5"}} {_quantile(vals, 0.5):.4f}')
            lines.append(f'vids_{name}_seconds{{quantile="0.95"}} {_quantile(vals, 0.95):.4f}')
            lines.append(f"vids_{name}_seconds_count {len(vals)}")
            lines.append(f"vids_{name}_seconds_sum {sum(vals):.4f}")
        return "\n".join(lines) + "\n"


def _quantile(sorted_values: Iterable[float], q: float) -> float:
    values = list(sorted_values)
    if not values:
        return 0.0
    index = min(len(values) - 1, max(0, math.ceil(q * len(values)) - 1))
    return values[index]


metrics = Metrics()
