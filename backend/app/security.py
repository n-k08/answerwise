import hashlib
import hmac
import secrets
import time
from collections import defaultdict, deque
from fastapi import Cookie, HTTPException, Request
from .store import store

ATTEMPTS = defaultdict(deque)


def hash_password(password):
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac('sha256', password.encode(), salt.encode(), 600000).hex()
    return f'{salt}${digest}'


def verify_password(password, encoded):
    salt, expected = encoded.split('$')
    actual = hashlib.pbkdf2_hmac('sha256', password.encode(), salt.encode(), 600000).hex()
    return hmac.compare_digest(actual, expected)


def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def current_user(session: str | None = Cookie(default=None)):
    sessions = store.list('sessions', token_hash=token_hash(session or ''))
    if not sessions or sessions[0]['expires'] < time.time():
        raise HTTPException(401, 'Please sign in')
    user = store.get('users', sessions[0]['user_id'])
    if not user:
        raise HTTPException(401, 'Please sign in')
    return user


def public_user(user):
    return {k: user[k] for k in ('id', 'name', 'email', 'role')}


def throttle(request: Request):
    key = request.client.host if request.client else 'local'
    attempts = ATTEMPTS[key]
    while attempts and attempts[0] < time.time() - 60:
        attempts.popleft()
    if len(attempts) >= 12:
        raise HTTPException(429, 'Too many attempts. Try again in one minute.')
    attempts.append(time.time())
