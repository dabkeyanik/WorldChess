"""JWT authentication utilities and FastAPI dependencies (Supabase JWT)."""

import os
from typing import Optional

import jwt
from fastapi import Depends, HTTPException
from fastapi.security import OAuth2PasswordBearer

from .models.users import User

SUPABASE_JWT_SECRET = os.environ.get('SUPABASE_JWT_SECRET', '')
_ALGORITHM = 'HS256'

oauth2_scheme = OAuth2PasswordBearer(tokenUrl='/api/auth/login', auto_error=False)


def decode_token(token: str) -> Optional[dict]:
    try:
        return jwt.decode(token, SUPABASE_JWT_SECRET, algorithms=[_ALGORITHM], audience='authenticated')
    except jwt.PyJWTError as e:
        print(f'[auth] JWT decode failed: {type(e).__name__}: {e}', flush=True)
        return None


async def get_current_user(token: Optional[str] = Depends(oauth2_scheme)) -> Optional[User]:
    if not token:
        return None
    payload = decode_token(token)
    if not payload:
        return None
    from .state import user_db  # avoid circular import at module level
    return user_db.get_user_by_id(payload['sub'])


async def require_user(user: Optional[User] = Depends(get_current_user)) -> User:
    if not user:
        raise HTTPException(status_code=401, detail='Authentication required')
    return user


async def get_token_payload(token: Optional[str] = Depends(oauth2_scheme)) -> dict:
    if not token:
        raise HTTPException(status_code=401, detail='Authentication required')
    payload = decode_token(token)
    if not payload:
        raise HTTPException(status_code=401, detail='Invalid or expired token')
    return payload
