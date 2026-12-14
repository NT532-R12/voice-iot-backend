"""Backend-managed demo accounts and revocable bearer sessions."""
import hashlib
import hmac
import re
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, Field, field_validator

router = APIRouter(prefix='/api/auth', tags=['authentication'])
_ITERATIONS = 310_000
_EMAIL = re.compile(r'^[^\s@]+@[^\s@]+\.[^\s@]+$')


class Credentials(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=8, max_length=128)

    @field_validator('email')
    @classmethod
    def normalize_email(cls, value: str) -> str:
        value = value.strip().lower()
        if not _EMAIL.fullmatch(value):
            raise ValueError('Invalid email address')
        return value


class Registration(Credentials):
    username: str = Field(min_length=1, max_length=80)

    @field_validator('username')
    @classmethod
    def normalize_username(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError('Username is required')
        return value


def _hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), salt, _ITERATIONS)
    return f'pbkdf2_sha256${_ITERATIONS}${salt.hex()}${digest.hex()}'


def _verify(password: str, stored: str) -> bool:
    try:
        algorithm, iterations, salt, expected = stored.split('$')
        if algorithm != 'pbkdf2_sha256':
            return False
        actual = hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), bytes.fromhex(salt), int(iterations))
        return hmac.compare_digest(actual, bytes.fromhex(expected))
    except (ValueError, TypeError):
        return False


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode('utf-8')).hexdigest()


def _new_session(conn, user_id: int) -> str:
    token = secrets.token_urlsafe(32)
    expiry = (datetime.now(timezone.utc) + timedelta(days=30)).isoformat()
    conn.execute('DELETE FROM user_sessions WHERE expires_at <= ?', (datetime.now(timezone.utc).isoformat(),))
    conn.execute('INSERT INTO user_sessions (token_hash, user_id, expires_at) VALUES (?, ?, ?)', (_token_hash(token), user_id, expiry))
    return token


def _public(user) -> dict:
    return {'id': user['id'], 'email': user['email'], 'username': user['username'], 'created_at': user['created_at']}


def _session(request: Request, authorization: str | None = Header(default=None)):
    if not authorization or not authorization.startswith('Bearer '):
        raise HTTPException(status_code=401, detail='Authentication required')
    token = authorization[7:].strip()
    with request.app.state.room_service.db._connect() as conn:
        user = conn.execute('SELECT u.* FROM users u JOIN user_sessions s ON s.user_id=u.id WHERE s.token_hash=? AND s.expires_at>?', (_token_hash(token), datetime.now(timezone.utc).isoformat())).fetchone()
    if user is None:
        raise HTTPException(status_code=401, detail='Invalid or expired session')
    return token, user


@router.post('/register', status_code=201)
def register(payload: Registration, request: Request):
    hashed = _hash_password(payload.password)
    try:
        with request.app.state.room_service.db._connect() as conn:
            cur = conn.execute('INSERT INTO users(email, username, password_hash, created_at) VALUES (?, ?, ?, ?)', (payload.email, payload.username, hashed, datetime.now(timezone.utc).isoformat()))
            user = conn.execute('SELECT * FROM users WHERE id=?', (cur.lastrowid,)).fetchone()
            token = _new_session(conn, user['id'])
    except sqlite3.IntegrityError as exc:
        raise HTTPException(status_code=409, detail='Email is already registered') from exc
    return {'access_token': token, 'token_type': 'bearer', 'user': _public(user)}


@router.post('/login')
def login(payload: Credentials, request: Request):
    with request.app.state.room_service.db._connect() as conn:
        user = conn.execute('SELECT * FROM users WHERE email=?', (payload.email,)).fetchone()
        # Use the same expensive password operation for unknown accounts.
        stored = user['password_hash'] if user else f'pbkdf2_sha256${_ITERATIONS}${"00" * 16}${"00" * 32}'
        if not _verify(payload.password, stored) or user is None:
            raise HTTPException(status_code=401, detail='Invalid email or password')
        token = _new_session(conn, user['id'])
    return {'access_token': token, 'token_type': 'bearer', 'user': _public(user)}


@router.get('/me')
def me(session=Depends(_session)):
    return _public(session[1])


@router.post('/logout')
def logout(request: Request, session=Depends(_session)):
    with request.app.state.room_service.db._connect() as conn:
        conn.execute('DELETE FROM user_sessions WHERE token_hash=?', (_token_hash(session[0]),))
    return {'status': 'ok'}
