from datetime import UTC, datetime, timedelta
from typing import Annotated

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from pwdlib import PasswordHash
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from config import settings
from database import get_async_db
import models

## Passwords are never stored as plain text, only as a hash
password_hash = PasswordHash.recommended()


def hash_password(password: str) -> str:
    return password_hash.hash(password)


def verify_password(password: str, hashed_password: str) -> bool:
    return password_hash.verify(password, hashed_password)



## Login tokens
# The secret key, algorithm and expiry time come from config.py, which loads them from .env.
# The app won't start without a SECRET_KEY, so tokens are always signed with a key you set.

# Checked when no account matches, so a wrong username takes as long as a wrong password
DUMMY_HASH = password_hash.hash("dummy-password")


def create_access_token(data: dict, expires_delta: timedelta | None = None) -> str:
    """Create a JWT access token."""
    to_encode = data.copy()
    if expires_delta:
        expire = datetime.now(UTC) + expires_delta
    else:
        expire = datetime.now(UTC) + timedelta(minutes=settings.access_token_expire_minutes)
    to_encode.update({"exp": expire})
    encoded_jwt = jwt.encode(
        to_encode,
        settings.secret_key.get_secret_value(),
        algorithm=settings.algorithm,
    )
    return encoded_jwt


def verify_access_token(token: str) -> str | None:
    """Verify a JWT access token and return the subject (user id) if valid."""
    try:
        payload = jwt.decode(
            token,
            settings.secret_key.get_secret_value(),
            algorithms=[settings.algorithm],
            # A token without an expiry time or a user id is rejected
            options={"require": ["exp", "sub"]},
        )
    except jwt.InvalidTokenError:
        return None
    else:
        return payload.get("sub")



## Checking the login token
# Reads the token from the "Authorization: Bearer <token>" header
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/user/token")


# Add this to a route to make it need a login. It gives the route the logged in user.
# The token is rejected if it was changed, has expired, or the account was deleted.
async def get_current_user(
    token: Annotated[str, Depends(oauth2_scheme)],
    db: Annotated[AsyncSession, Depends(get_async_db)],
) -> models.User:
    login_error = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Not logged in or login has expired",
        headers={"WWW-Authenticate": "Bearer"}
    )
    user_id = verify_access_token(token)
    if user_id is None:
        raise login_error
    try:
        user_id_int = int(user_id)
    except (TypeError, ValueError):
        raise login_error
    result = await db.execute(
        select(models.User).where(models.User.id == user_id_int),
    )
    user = result.scalars().first()
    if not user:
        raise login_error
    return user


# Shortcut for routes: write "current_user: CurrentUser" to make a route need a login
CurrentUser = Annotated[models.User, Depends(get_current_user)]
