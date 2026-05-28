"""JWT authentication utilities and FastAPI dependencies (Supabase JWT)."""

import os
from typing import Optional

import jwt
from jwt import PyJWKClient
from fastapi import Depends, HTTPException
from fastapi.security import OAuth2PasswordBearer

from .models.users import User

SUPABASE_JWT_SECRET = os.environ.get('SUPABASE_JWT_SECRET', '')
_JWKS_URL = 'https://htlmgcyiumdpqxdyvocw.supabase.co/auth/v1/.well-known/jwks.json'
_jwks_client = PyJWKClient(_JWKS_URL, cache_keys=True)

oauth2_scheme = OAuth2PasswordBearer(tokenUrl='/api/auth/login', auto_error=False)


def decode_token(token: str) -> Optional[dict]:
    # OAuth tokens (Google etc.) use ES256 — verify via JWKS
    try:
        signing_key = _jwks_client.get_signing_key_from_jwt(token)
        return jwt.decode(token, signing_key.key, algorithms=['ES256', 'RS256'], audience='authenticated')
    except Exception as e:
        print(f'[auth] JWKS path failed: {type(e).__name__}: {e}', flush=True)
    # Email/password tokens use HS256 — verify via JWT secret
    try:
        return jwt.decode(token, SUPABASE_JWT_SECRET, algorithms=['HS256'], audience='authenticated')
    except jwt.PyJWTError as e:
        print(f'[auth] HS256 path failed: {type(e).__name__}: {e}', flush=True)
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
