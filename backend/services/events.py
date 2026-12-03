"""轻量进程内发布/订阅总线。

可集成性战术：作业生命周期事件可被 Webhook、审计、前端轮询之外的消费者订阅，
新增订阅者不需要修改任务队列本身。
"""

from __future__ import annotations

import logging
import threading
from collections import defaultdict
from typing import Any, Callable

logger = logging.getLogger(__name__)


class EventBus:
    def __init__(self) -> None:
        self._subscribers: dict[str, list[Callable[[dict[str, Any]], None]]] = defaultdict(list)
        self._lock = threading.Lock()

    def subscribe(self, topic: str, handler: Callable[[dict[str, Any]], None]) -> None:
        with self._lock:
            self._subscribers[topic].append(handler)

    def publish(self, topic: str, payload: dict[str, Any]) -> None:
        with self._lock:
            handlers = list(self._subscribers.get(topic, ())) + list(self._subscribers.get("*", ()))
        for handler in handlers:
            try:
                handler({"topic": topic, **payload})
            except Exception:  # 订阅者故障不得影响主流程
                logger.exception("event handler failed", extra={"event": topic})
