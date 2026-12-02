from typing import Annotated
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import select, or_
from sqlalchemy.ext.asyncio import AsyncSession
import models
from auth import verify_password, create_access_token, DUMMY_HASH
from database import get_async_db
from schemas import Token

## Login API ##
# Included in main.py with the prefix /api/login
router = APIRouter()


# Log in with an email or a username
@router.post("", response_model=Token)
async def login(
    form_data: Annotated[OAuth2PasswordRequestForm, Depends()],
    db: Annotated[AsyncSession, Depends(get_async_db)]
):
    login_name = form_data.username.strip().lower()
    result = await db.execute(select(models.User).where(
        or_(models.User.email == login_name, models.User.username == login_name)
    ))
    user = result.scalars().first()
    # The password is always checked, and the error never says which part was wrong,
    # so nobody can use this to find out which emails or usernames have an account
    password_hash = user.password_hash if user else DUMMY_HASH
    if not verify_password(form_data.password, password_hash) or not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email/username or password",
            headers={"WWW-Authenticate": "Bearer"}
        )
    return {"access_token": create_access_token(user.id), "token_type": "bearer"}
