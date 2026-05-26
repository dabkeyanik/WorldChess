"""JWT authentication utilities and FastAPI dependencies."""

import os
import time
from typing import Optional

import jwt
from fastapi import Depends, HTTPException
from fastapi.security import OAuth2PasswordBearer

from .models.users import User

JWT_SECRET = os.environ.get('JWT_SECRET', 'worldchess-dev-secret-change-in-prod')
JWT_ALGORITHM = 'HS256'
JWT_EXPIRY = 30 * 24 * 3600  # 30 days

oauth2_scheme = OAuth2PasswordBearer(tokenUrl='/api/auth/login', auto_error=False)


def create_token(user_id: int) -> str:
    now = int(time.time())
    return jwt.encode(
        {'sub': str(user_id), 'iat': now, 'exp': now + JWT_EXPIRY},
        JWT_SECRET, algorithm=JWT_ALGORITHM,
    )


def decode_token(token: str) -> Optional[dict]:
    try:
        return jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
    except jwt.PyJWTError:
        return None


async def get_current_user(token: Optional[str] = Depends(oauth2_scheme)) -> Optional[User]:
    if not token:
        return None
    payload = decode_token(token)
    if not payload:
        return None
    from .state import user_db  # avoid circular import at module level
    return user_db.get_user_by_id(int(payload['sub']))


async def require_user(user: Optional[User] = Depends(get_current_user)) -> User:
    if not user:
        raise HTTPException(status_code=401, detail='Authentication required')
    return user
