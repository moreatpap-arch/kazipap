"""Redis-based distributed rate limiter for multi-worker deployments."""

import os
import secrets
import time
from functools import wraps
from typing import Optional

from fastapi import HTTPException, Request

try:
    import redis
    REDIS_AVAILABLE = True
except ImportError:
    REDIS_AVAILABLE = False


class RateLimiter:
    """Distributed rate limiter using Redis."""

    def __init__(
        self,
        redis_url: Optional[str] = None,
        default_limit: int = 100,
        default_window: int = 60,
    ):
        self.redis_url = redis_url or os.environ.get("KAZIPAP_REDIS_URL", "redis://localhost:6379/0")
        self.default_limit = default_limit
        self.default_window = default_window
        self._client = None
        self._local_fallback = {}  # In-memory fallback

    def _get_client(self):
        if self._client is None and REDIS_AVAILABLE:
            try:
                self._client = redis.from_url(self.redis_url, decode_responses=True)
                # Test connection
                self._client.ping()
            except Exception:
                self._client = None
        return self._client

    def _get_key(self, identifier: str, bucket: str) -> str:
        return f"ratelimit:{bucket}:{identifier}"

    def check_limit(
        self,
        identifier: str,
        bucket: str,
        limit: Optional[int] = None,
        window: Optional[int] = None,
    ) -> tuple[bool, int, int]:
        """
        Check if request is within rate limit.
        Returns: (allowed, remaining, reset_time)
        """
        limit = limit or self.default_limit
        window = window or self.default_window
        key = self._get_key(identifier, bucket)
        client = self._get_client()
        now = int(time.time())
        window_start = now - window

        if client:
            try:
                # Use Redis sorted set for sliding window
                pipe = client.pipeline()
                pipe.zremrangebyscore(key, 0, window_start)
                pipe.zcard(key)
                # A timestamp alone collides for requests arriving in the same second,
                # which would undercount high-volume bursts in the sliding window.
                pipe.zadd(key, {f"{now}:{secrets.token_urlsafe(12)}": now})
                pipe.expire(key, window + 1)
                results = pipe.execute()

                current_count = results[1]
                if current_count >= limit:
                    # Get oldest entry to calculate reset time
                    oldest = client.zrange(key, 0, 0, withscores=True)
                    reset_time = int(oldest[0][1]) + window if oldest else now + window
                    return False, 0, reset_time

                return True, limit - current_count - 1, now + window
            except Exception:
                pass  # Fall through to local fallback

        # Local in-memory fallback
        if identifier not in self._local_fallback:
            self._local_fallback[identifier] = {}
        if bucket not in self._local_fallback[identifier]:
            self._local_fallback[identifier][bucket] = []

        hits = self._local_fallback[identifier][bucket]
        # Clean old entries
        hits[:] = [t for t in hits if t > window_start]

        if len(hits) >= limit:
            reset_time = hits[0] + window if hits else now + window
            return False, 0, reset_time

        hits.append(now)
        return True, limit - len(hits), now + window


# Global rate limiter instance
_rate_limiter = None


def get_rate_limiter() -> RateLimiter:
    global _rate_limiter
    if _rate_limiter is None:
        _rate_limiter = RateLimiter()
    return _rate_limiter


def rate_limit_dependency(
    bucket: str,
    limit: int = 100,
    window: int = 60,
    identifier_func=None,
):
    """FastAPI dependency for rate limiting."""
    def dependency(request: Request):
        limiter = get_rate_limiter()
        identifier = identifier_func(request) if identifier_func else (
            request.client.host if request.client else "unknown"
        )
        allowed, remaining, reset_time = limiter.check_limit(identifier, bucket, limit, window)

        # Add rate limit headers
        request.state.rate_limit_remaining = remaining
        request.state.rate_limit_reset = reset_time

        if not allowed:
            raise HTTPException(
                status_code=429,
                detail=f"Rate limit exceeded. Try again in {reset_time - int(time.time())} seconds.",
                headers={
                    "X-RateLimit-Limit": str(limit),
                    "X-RateLimit-Remaining": "0",
                    "X-RateLimit-Reset": str(reset_time),
                    "Retry-After": str(max(1, reset_time - int(time.time()))),
                },
            )

        # Add headers to response later via middleware
        return True

    return dependency


def add_rate_limit_headers(request: Request, response):
    """Add rate limit headers to response."""
    if hasattr(request.state, "rate_limit_remaining"):
        response.headers["X-RateLimit-Remaining"] = str(request.state.rate_limit_remaining)
    if hasattr(request.state, "rate_limit_reset"):
        response.headers["X-RateLimit-Reset"] = str(request.state.rate_limit_reset)
