import logging
import time
from typing import AsyncGenerator, Optional
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from app.core.config import settings

logger = logging.getLogger("propos.db")

# Mask password in DATABASE_URL for secure logging
masked_url = settings.DATABASE_URL
if "@" in masked_url and "://" in masked_url:
    protocol_part, rest = masked_url.split("://", 1)
    creds, host_part = rest.split("@", 1)
    user = creds.split(":")[0] if ":" in creds else creds
    masked_url = f"{protocol_part}://{user}:*****@{host_part}"

logger.info(f"Initializing Async Database Engine with target: {masked_url}")

# Circuit breaker so unreachable direct Postgres does not stall every request for 1.5s
_DB_UNAVAILABLE_UNTIL: float = 0.0
_DB_COOLDOWN_SECONDS: float = 30.0


def mark_db_unavailable(reason: str = "") -> None:
    """Temporarily skip direct Postgres attempts when connection times out or is refused."""
    global _DB_UNAVAILABLE_UNTIL
    _DB_UNAVAILABLE_UNTIL = time.time() + _DB_COOLDOWN_SECONDS
    if reason:
        logger.warning(f"Direct DB circuit breaker opened for {_DB_COOLDOWN_SECONDS}s: {reason}")


def is_db_available() -> bool:
    return engine is not None and time.time() >= _DB_UNAVAILABLE_UNTIL


try:
    connect_args = {
        "timeout": 1.5,
        "command_timeout": 1.5
    }
    engine = create_async_engine(
        settings.DATABASE_URL,
        echo=False,
        future=True,
        pool_pre_ping=True,
        pool_size=5,
        max_overflow=10,
        connect_args=connect_args
    )
    logger.info("Database Engine initialized with 1.5s connection timeout protection.")
except Exception as e:
    logger.error(f"Failed to create Database Engine: {str(e)}", exc_info=True)
    engine = None


AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autocommit=False,
    autoflush=False
) if engine else None


async def get_db() -> AsyncGenerator[Optional[AsyncSession], None]:
    if not AsyncSessionLocal or not is_db_available():
        yield None
        return

    session = AsyncSessionLocal()
    try:
        yield session
    finally:
        await session.close()
