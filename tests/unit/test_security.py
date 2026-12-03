import time

from backend.core.security import TokenBucketLimiter, SECURITY_HEADERS


def test_token_bucket_blocks_then_refills():
    limiter = TokenBucketLimiter()
    for _ in range(5):
        assert limiter.check("k", 5) is None
    wait = limiter.check("k", 5)
    assert wait is not None and wait > 0
    # 不同 key 互不影响
    assert limiter.check("other", 5) is None


def test_security_headers_declared():
    assert SECURITY_HEADERS["X-Content-Type-Options"] == "nosniff"
    assert "default-src 'self'" in SECURITY_HEADERS["Content-Security-Policy"]
