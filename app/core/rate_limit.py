import asyncio
import logging
import math
import time
from collections import deque
from dataclasses import dataclass
from typing import Deque, Dict, Optional, Tuple
from fastapi import Request

logger = logging.getLogger("propos.ratelimit")


@dataclass(frozen=True)
class RateLimitRule:
    bucket: str
    limit: int
    window_seconds: int


@dataclass(frozen=True)
class RateLimitDecision:
    allowed: bool
    rule: RateLimitRule
    remaining: int
    reset_after: int
    retry_after: int


EXEMPT_PATHS = {"/", "/health", "/docs", "/redoc", "/openapi.json"}


def extract_client_ip(request: Request) -> str:
    """Resolve client IP safely behind reverse proxies or direct connections."""
    forwarded_for = request.headers.get("x-forwarded-for")
    if forwarded_for:
        first_ip = forwarded_for.split(",")[0].strip()
        if first_ip:
            return first_ip
    real_ip = request.headers.get("x-real-ip")
    if real_ip and real_ip.strip():
        return real_ip.strip()
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def resolve_rate_limit_rule(method: str, path: str, api_prefix: str = "/api/v1") -> Optional[RateLimitRule]:
    """Select the rate-limit policy for the incoming HTTP method and path."""
    upper_method = method.upper()
    if upper_method == "OPTIONS":
        return None

    normalized_path = path.rstrip("/") or "/"
    if normalized_path in EXEMPT_PATHS or normalized_path == f"{api_prefix}/openapi.json":
        return None

    if normalized_path in {f"{api_prefix}/auth/request-otp", f"{api_prefix}/auth/forgot-password"}:
        return RateLimitRule(bucket="auth_otp_request", limit=5, window_seconds=60)

    if normalized_path in {f"{api_prefix}/auth/verify-otp", f"{api_prefix}/auth/reset-password"}:
        return RateLimitRule(bucket="auth_otp_verify", limit=10, window_seconds=60)

    if normalized_path in {f"{api_prefix}/auth/login", f"{api_prefix}/auth/register"}:
        return RateLimitRule(bucket="auth_credentials", limit=12, window_seconds=60)

    if normalized_path == f"{api_prefix}/auth/check-email":
        return RateLimitRule(bucket="auth_lookup", limit=30, window_seconds=60)

    if normalized_path.startswith(f"{api_prefix}/ai"):
        return RateLimitRule(bucket="ai_inference", limit=30, window_seconds=60)

    if normalized_path == f"{api_prefix}/logs":
        return RateLimitRule(bucket="client_logs", limit=300, window_seconds=60)

    if normalized_path == f"{api_prefix}/payments/webhook":
        return None

    if normalized_path.startswith(f"{api_prefix}/payments"):
        return RateLimitRule(bucket="payments_checkout", limit=20, window_seconds=60)

    if upper_method in {"POST", "PUT", "PATCH", "DELETE"}:
        return RateLimitRule(bucket="api_write", limit=60, window_seconds=60)

    return RateLimitRule(bucket="api_read", limit=180, window_seconds=60)


class SlidingWindowRateLimiter:
    """Async-safe in-memory sliding-window rate limiter with stale-bucket pruning."""

    def __init__(self, cleanup_interval_seconds: int = 120) -> None:
        self._hits: Dict[Tuple[str, str], Deque[float]] = {}
        self._lock = asyncio.Lock()
        self._cleanup_interval = cleanup_interval_seconds
        self._last_cleanup = time.monotonic()

    async def check(self, client_key: str, rule: RateLimitRule) -> RateLimitDecision:
        now = time.monotonic()
        cutoff = now - rule.window_seconds
        store_key = (rule.bucket, client_key)

        async with self._lock:
            self._maybe_cleanup(now)

            bucket_hits = self._hits.get(store_key)
            if bucket_hits is None:
                bucket_hits = deque()
                self._hits[store_key] = bucket_hits

            while bucket_hits and bucket_hits[0] <= cutoff:
                bucket_hits.popleft()

            if len(bucket_hits) >= rule.limit:
                oldest = bucket_hits[0]
                retry_after = max(1, int(math.ceil(oldest + rule.window_seconds - now)))
                return RateLimitDecision(
                    allowed=False,
                    rule=rule,
                    remaining=0,
                    reset_after=retry_after,
                    retry_after=retry_after,
                )

            bucket_hits.append(now)
            remaining = max(0, rule.limit - len(bucket_hits))
            oldest = bucket_hits[0]
            reset_after = max(1, int(math.ceil(oldest + rule.window_seconds - now)))
            return RateLimitDecision(
                allowed=True,
                rule=rule,
                remaining=remaining,
                reset_after=reset_after,
                retry_after=0,
            )

    def _maybe_cleanup(self, now: float) -> None:
        if now - self._last_cleanup < self._cleanup_interval:
            return
        self._last_cleanup = now
        stale_keys = [
            key for key, hits in self._hits.items()
            if not hits or (now - hits[-1]) > 900
        ]
        for key in stale_keys:
            del self._hits[key]


rate_limiter = SlidingWindowRateLimiter()
