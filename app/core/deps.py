from typing import AsyncGenerator, Optional
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from jose import jwt, JWTError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from app.db.session import get_db
from app.core.config import settings
from app.models.models import User

oauth2_scheme = OAuth2PasswordBearer(tokenUrl=f"{settings.API_V1_STR}/auth/login", auto_error=False)

import asyncio
import logging
import uuid

logger = logging.getLogger(__name__)

async def get_current_user(
    db: Optional[AsyncSession] = Depends(get_db),
    token: str = Depends(oauth2_scheme)
) -> User:
    if not token:
        logger.warning("[AUTH STEP] get_current_user rejected: missing bearer token")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate authentication credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate authentication credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        user_id: str = payload.get("sub")
        tenant_id: str = payload.get("tenant_id")
        role: str = payload.get("role", "builder_admin")
        if user_id is None:
            logger.warning("[AUTH STEP] get_current_user rejected: JWT missing sub")
            raise credentials_exception
        logger.info("[AUTH STEP] get_current_user decoded JWT user_id=%s tenant_id=%s role=%s", user_id, tenant_id, role)
    except JWTError as exc:
        logger.warning("[AUTH STEP] get_current_user rejected: invalid JWT (%s)", exc)
        raise credentials_exception

    if db:
        try:
            res_task = db.execute(select(User).where(User.id == user_id))
            result = await asyncio.wait_for(res_task, timeout=0.5)
            user = result.scalars().first()
            if user:
                logger.info("[AUTH STEP] get_current_user loaded DB user email=%s", user.email)
                return user
        except BaseException as exc:
            logger.warning("[AUTH STEP] get_current_user DB lookup skipped (%s)", exc)

    from app.core.supabase_rest import ensure_valid_tenant_id
    valid_t_id = await ensure_valid_tenant_id(tenant_id)
    u_uuid = uuid.UUID(user_id) if user_id and len(user_id) == 36 else uuid.uuid4()
    t_uuid = uuid.UUID(valid_t_id)

    return User(
        id=u_uuid,
        tenant_id=t_uuid,
        name=payload.get("name") or "Authenticated User",
        email=payload.get("email") or "user@propos.ai",
        role=role,
        is_active=True
    )

async def get_optional_current_user(
    db: Optional[AsyncSession] = Depends(get_db),
    token: str = Depends(oauth2_scheme)
) -> User | None:
    if not token:
        return None
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        user_id: str = payload.get("sub")
        tenant_id: str = payload.get("tenant_id")
        role: str = payload.get("role", "builder_admin")
        if not user_id:
            return None
        logger.info("[AUTH STEP] get_optional_current_user decoded JWT user_id=%s role=%s", user_id, role)
            
        if db:
            try:
                res_task = db.execute(select(User).where(User.id == user_id))
                result = await asyncio.wait_for(res_task, timeout=0.5)
                user = result.scalars().first()
                if user:
                    return user
            except BaseException:
                pass

        from app.core.supabase_rest import ensure_valid_tenant_id
        valid_t_id = await ensure_valid_tenant_id(tenant_id)
        u_uuid = uuid.UUID(user_id) if user_id and len(user_id) == 36 else uuid.uuid4()
        t_uuid = uuid.UUID(valid_t_id)

        return User(
            id=u_uuid,
            tenant_id=t_uuid,
            name=payload.get("name") or "Authenticated User",
            email=payload.get("email") or "user@propos.ai",
            role=role,
            is_active=True
        )
    except Exception as exc:
        logger.warning("[AUTH STEP] get_optional_current_user token decode failed: %s", exc)
        return None


