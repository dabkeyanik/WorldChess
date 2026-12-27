"""JWT authentication utilities and FastAPI dependencies (Supabase JWT)."""

import logging
import os
from typing import Optional

import jwt
from jwt import PyJWKClient
from fastapi import Depends, HTTPException
from fastapi.security import OAuth2PasswordBearer

from .models.users import User

SUPABASE_JWT_SECRET = os.environ.get('SUPABASE_JWT_SECRET', '')
_SUPABASE_URL = os.environ.get('SUPABASE_URL', 'https://htlmgcyiumdpqxdyvocw.supabase.co').rstrip('/')
_JWKS_URL = f'{_SUPABASE_URL}/auth/v1/.well-known/jwks.json'
_jwks_client = PyJWKClient(_JWKS_URL, cache_keys=True)

logger = logging.getLogger(__name__)

oauth2_scheme = OAuth2PasswordBearer(tokenUrl='/api/auth/login', auto_error=False)


# Tolerate small clock differences between Supabase and this server, so a
# token issued a moment ago is not refused as "not yet valid".
_LEEWAY_SECONDS = 60


def decode_token(token: str) -> Optional[dict]:
    try:
        alg = jwt.get_unverified_header(token).get('alg')
    except jwt.PyJWTError:
        return None
    if alg == 'HS256':
        # Email/password tokens on older projects: verify with the JWT secret.
        try:
            return jwt.decode(token, SUPABASE_JWT_SECRET, algorithms=['HS256'],
                              audience='authenticated', leeway=_LEEWAY_SECONDS)
        except jwt.PyJWTError as exc:
            logger.info('Rejected HS256 token: %s', exc)
            return None
    # OAuth tokens (Google etc.) use asymmetric keys: verify via JWKS. A cold
    # start can fail the first key fetch, so try once more before refusing.
    for attempt in range(2):
        try:
            signing_key = _jwks_client.get_signing_key_from_jwt(token)
            return jwt.decode(token, signing_key.key, algorithms=['ES256', 'RS256'],
                              audience='authenticated', leeway=_LEEWAY_SECONDS)
        except jwt.PyJWKClientError as exc:
            logger.warning('Could not fetch Supabase signing keys (attempt %d): %s', attempt + 1, exc)
        except jwt.PyJWTError as exc:
            logger.info('Rejected %s token: %s', alg, exc)
            return None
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
