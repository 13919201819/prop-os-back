import os
import time
import logging
from typing import Any, Dict, Optional
from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from app.core.config import settings
from app.core.rate_limit import extract_client_ip, rate_limiter, resolve_rate_limit_rule
from app.api.v1.api import api_router

# Resolve log path safely across local monorepo (../app.log) and Docker (/app/app.log)
_default_local_log = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "app.log"))
_docker_fallback_log = os.path.abspath(os.path.join(os.path.dirname(__file__), "app.log"))
ROOT_LOG_PATH = os.getenv("LOG_FILE_PATH") or (
    _docker_fallback_log if os.path.abspath(os.path.dirname(__file__)) == "/app" else _default_local_log
)

LOG_FORMAT = "[%(asctime)s] [%(levelname)s] [%(name)s]: %(message)s"
LOG_DATEFMT = "%Y-%m-%d %H:%M:%S"

formatter = logging.Formatter(LOG_FORMAT, datefmt=LOG_DATEFMT)

stream_handler = logging.StreamHandler()
stream_handler.setLevel(logging.INFO)
stream_handler.setFormatter(formatter)

root_logger = logging.getLogger()
root_logger.setLevel(logging.INFO)
root_logger.handlers.clear()
root_logger.addHandler(stream_handler)

file_handler = None
try:
    file_handler = logging.FileHandler(ROOT_LOG_PATH, mode="a", encoding="utf-8")
    file_handler.setLevel(logging.INFO)
    file_handler.setFormatter(formatter)
    root_logger.addHandler(file_handler)
except OSError:
    file_handler = None

# Attach file handler to uvicorn loggers as well so every server log lands in /app.log
for uv_name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
    uv_logger = logging.getLogger(uv_name)
    if file_handler and not any(isinstance(h, logging.FileHandler) and getattr(h, "baseFilename", None) == file_handler.baseFilename for h in uv_logger.handlers):
        uv_logger.addHandler(file_handler)

logger = logging.getLogger("propos.backend")
frontend_logger = logging.getLogger("propos.frontend")
ratelimit_logger = logging.getLogger("propos.ratelimit")
logger.info(f"Initialized application logging to {ROOT_LOG_PATH}")

app = FastAPI(
    title=settings.PROJECT_NAME,
    version=settings.VERSION,
    openapi_url=f"{settings.API_V1_STR}/openapi.json"
)


# Request Logging & Sliding-Window Rate Limiting Middleware
# Registered BEFORE CORSMiddleware so CORS wraps responses (including HTTP 429).
@app.middleware("http")
async def log_and_rate_limit_requests(request: Request, call_next):
    start_time = time.time()
    path = request.url.path
    query = f"?{request.url.query}" if request.url.query else ""
    method = request.method
    client_host = extract_client_ip(request)

    if path != f"{settings.API_V1_STR}/logs":
        logger.info(f"Incoming Request: {method} {path}{query} from {client_host}")

    rate_headers: Dict[str, str] = {}
    if settings.RATE_LIMIT_ENABLED:
        rule = resolve_rate_limit_rule(method, path, settings.API_V1_STR)
        if rule is not None:
            decision = await rate_limiter.check(client_host, rule)
            rate_headers = {
                "X-RateLimit-Limit": str(rule.limit),
                "X-RateLimit-Remaining": str(decision.remaining),
                "X-RateLimit-Reset": str(decision.reset_after),
                "X-RateLimit-Policy": f"{rule.bucket};w={rule.window_seconds};n={rule.limit}",
            }
            if not decision.allowed:
                process_time = (time.time() - start_time) * 1000
                rate_headers["Retry-After"] = str(decision.retry_after)
                ratelimit_logger.warning(
                    f"[RATE LIMIT] Blocked {method} {path}{query} from {client_host} "
                    f"(bucket={rule.bucket}, limit={rule.limit}/{rule.window_seconds}s, "
                    f"retry_after={decision.retry_after}s, {process_time:.2f}ms)"
                )
                msg = f"Too many requests. Please wait {decision.retry_after} seconds before trying again."
                return JSONResponse(
                    status_code=429,
                    content={
                        "detail": msg,
                        "error": msg,
                        "bucket": rule.bucket,
                        "limit": rule.limit,
                        "window_seconds": rule.window_seconds,
                        "retry_after": decision.retry_after,
                    },
                    headers=rate_headers,
                )

    try:
        response = await call_next(request)
        for hk, hv in rate_headers.items():
            response.headers[hk] = hv
        process_time = (time.time() - start_time) * 1000
        if path != f"{settings.API_V1_STR}/logs":
            logger.info(f"Completed Request: {method} {path}{query} -> Status {response.status_code} ({process_time:.2f}ms)")
        return response
    except Exception as exc:
        process_time = (time.time() - start_time) * 1000
        logger.error(f"Request Error: {method} {path}{query} -> {str(exc)} ({process_time:.2f}ms)", exc_info=True)
        raise exc


# CORS Configuration (outermost middleware so even 429 responses receive CORS headers)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_origin_regex=settings.ALLOWED_ORIGIN_REGEX,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-RateLimit-Limit", "X-RateLimit-Remaining", "X-RateLimit-Reset", "X-RateLimit-Policy", "Retry-After"],
)


class ClientLogEntry(BaseModel):
    step: str
    level: Optional[str] = "INFO"
    details: Optional[Dict[str, Any]] = None


@app.post(f"{settings.API_V1_STR}/logs", tags=["Logs"])
async def ingest_client_log(entry: ClientLogEntry):
    lvl = (entry.level or "INFO").upper()
    details_str = f" | details={entry.details}" if entry.details else ""
    msg = f"[STEP] {entry.step}{details_str}"
    if lvl == "ERROR":
        frontend_logger.error(msg)
    elif lvl in ("WARN", "WARNING"):
        frontend_logger.warning(msg)
    else:
        frontend_logger.info(msg)
    return {"logged": True}


app.include_router(api_router, prefix=settings.API_V1_STR)


@app.get("/", tags=["Health"])
@app.get("/health", tags=["Health"])
async def health_check():
    logger.info("Health check endpoint accessed")
    return {
        "status": "healthy",
        "service": settings.PROJECT_NAME,
        "version": settings.VERSION,
        "api_v1": f"{settings.API_V1_STR}"
    }


@app.get("/favicon.ico", include_in_schema=False)
async def favicon():
    return Response(status_code=204)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host=settings.HOST, port=int(settings.PORT), reload=True)
