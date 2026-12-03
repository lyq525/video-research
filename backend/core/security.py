"""安全横切组件：令牌桶限流、写操作鉴权、安全响应头。"""

from __future__ import annotations

import threading
import time

from fastapi import Request
from fastapi.responses import JSONResponse

from .errors import RateLimitError, UnauthorizedError


class TokenBucketLimiter:
    """按 key（IP / API Key）限流，防止检索与上传接口被滥用（DoS 缓解）。"""

    def __init__(self) -> None:
        self._buckets: dict[str, tuple[float, float]] = {}
        self._lock = threading.Lock()

    def check(self, key: str, rate_per_min: int) -> float | None:
        """允许则返回 None；否则返回建议的 Retry-After 秒数。"""
        rate = max(1, rate_per_min)
        capacity = float(rate)
        refill = rate / 60.0
        now = time.monotonic()
        with self._lock:
            tokens, last = self._buckets.get(key, (capacity, now))
            tokens = min(capacity, tokens + (now - last) * refill)
            if tokens < 1.0:
                wait = (1.0 - tokens) / refill
                self._buckets[key] = (tokens, now)
                return max(0.5, wait)
            self._buckets[key] = (tokens - 1.0, now)
        return None


limiter = TokenBucketLimiter()


def client_key(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
    return forwarded or (request.client.host if request.client else "unknown")


def require_write_key(request: Request) -> None:
    container = request.app.state.container
    expected = container.settings.api_key
    if not expected:
        return
    provided = request.headers.get("x-api-key", "")
    if provided != expected:
        raise UnauthorizedError("写操作需要有效的 API Key", hint="在请求头中提供 X-API-Key")


SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Content-Security-Policy": (
        "default-src 'self'; img-src 'self' data: blob:; media-src 'self' blob:; "
        "style-src 'self' 'unsafe-inline'; script-src 'self'; connect-src 'self'; "
        "font-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
    ),
}


class SecurityHeadersMiddleware:
    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_wrapper(message):
            if message["type"] == "http.response.start":
                headers = message.setdefault("headers", [])
                for key, value in SECURITY_HEADERS.items():
                    headers.append((key.lower().encode(), value.encode()))
            await send(message)

        await self.app(scope, receive, send_wrapper)


async def rate_limit_response(error: RateLimitError) -> JSONResponse:
    return JSONResponse(
        status_code=429,
        content=error.to_dict(),
        headers={"Retry-After": str(int(error.details.get("retry_after", 1)))},
    )
