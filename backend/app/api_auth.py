"""Auth endpoints: register, login, me, heartbeat."""

import re

from fastapi import APIRouter, HTTPException, Depends
from passlib.context import CryptContext
from pydantic import BaseModel

from .auth import create_token, require_user
from .models.users import User
from .state import user_db

router = APIRouter(prefix='/auth', tags=['auth'])
pwd = CryptContext(schemes=['bcrypt'], deprecated='auto')

_EMAIL_RE = re.compile(r'^[^@\s]+@[^@\s]+\.[^@\s]+$')
_USERNAME_RE = re.compile(r'^[a-zA-Z0-9_-]{2,30}$')


class RegisterBody(BaseModel):
    username: str
    email: str
    password: str


class LoginBody(BaseModel):
    email: str
    password: str


@router.post('/register', status_code=201)
async def register(body: RegisterBody):
    username = body.username.strip()
    email = body.email.strip().lower()
    if not _USERNAME_RE.match(username):
        raise HTTPException(400, 'Username must be 2–30 chars: letters, numbers, _ or -')
    if not _EMAIL_RE.match(email):
        raise HTTPException(400, 'Invalid email address')
    if len(body.password) < 6:
        raise HTTPException(400, 'Password must be at least 6 characters')
    try:
        pw_hash = pwd.hash(body.password)
        user = user_db.create_user(username, email, pw_hash)
    except Exception as exc:
        msg = str(exc).lower()
        if 'username' in msg:
            raise HTTPException(409, 'Username already taken')
        if 'email' in msg:
            raise HTTPException(409, 'Email already registered')
        raise HTTPException(500, 'Registration failed')
    return {'token': create_token(user.id), 'user': user.to_dict()}


@router.post('/login')
async def login(body: LoginBody):
    user = user_db.get_user_by_email(body.email.strip().lower())
    if not user or not pwd.verify(body.password, user.password_hash):
        raise HTTPException(401, 'Invalid email or password')
    user_db.update_last_seen(user.id)
    return {'token': create_token(user.id), 'user': user.to_dict()}


@router.get('/me')
async def me(user: User = Depends(require_user)):
    return user.to_dict()


@router.post('/heartbeat')
async def heartbeat(user: User = Depends(require_user)):
    user_db.update_last_seen(user.id)
    return {'ok': True}
