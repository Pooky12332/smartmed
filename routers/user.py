from datetime import timedelta
from typing import Annotated
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import select, or_
from sqlalchemy.ext.asyncio import AsyncSession
import models
from auth import hash_password, verify_password, create_access_token, CurrentUser, DUMMY_HASH
from config import settings
from database import get_async_db
from schemas import UserCreate, UserResponse, UserUpdate, Token, ChangePasswordRequest

## Users API ##
# Included in main.py with the prefix /api/user
router = APIRouter()


# Create a user account
@router.post("", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
async def create_user(user: UserCreate, db: Annotated[AsyncSession, Depends(get_async_db)]):
    if user.username is not None:
        result = await db.execute(select(models.User).where(models.User.username == user.username))
        existing_user = result.scalars().first()
        if existing_user:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Username already exists")
    if user.email is not None:
        result = await db.execute(select(models.User).where(models.User.email == user.email))
        existing_email = result.scalars().first()
        if existing_email:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Email already exists")
    new_user = models.User(
        full_name = user.full_name,
        username = user.username,
        email = user.email,
        password_hash = hash_password(user.password),
        phone_number = user.phone_number,
        diabetes_type = user.diabetes_type.value
    )
    db.add(new_user)
    await db.commit()
    await db.refresh(new_user)
    return new_user



# Log in with an email or a username, and get back a login token
@router.post("/token", response_model=Token)
async def login_for_access_token(
    form_data: Annotated[OAuth2PasswordRequestForm, Depends()],
    db: Annotated[AsyncSession, Depends(get_async_db)]
):
    # Look up the user by their email or username (stored in lowercase)
    # Note OAuth2PasswordRequestForm uses the "username" field for either one
    login_name = form_data.username.strip().lower()
    result = await db.execute(select(models.User).where(
        or_(models.User.email == login_name, models.User.username == login_name)
    ))
    user = result.scalars().first()
    # Verify the user exists and the password is correct
    # Don't reveal which one failed (security best practice). The password is always checked,
    # even with no matching account, so a wrong username takes as long as a wrong password.
    password_hash = user.password_hash if user else DUMMY_HASH
    if not verify_password(form_data.password, password_hash) or not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email/username or password",
            headers={"WWW-Authenticate": "Bearer"}
        )
    # Create the access token with the user_id as subject
    access_token_expires = timedelta(minutes=settings.access_token_expire_minutes)
    access_token = create_access_token(data={"sub": str(user.id)}, expires_delta=access_token_expires)
    return Token(access_token=access_token, token_type="bearer")



# Get the logged in user's own account (used by static/js/auth.js)
# Must stay above /{user_id}, or "me" would be read as a user id
@router.get("/me", response_model=UserResponse)
async def get_me(current_user: CurrentUser):
    return current_user



# Change your own password. The current password is checked first, so a stolen
# login token on its own can't be used to set a new password and lock the user out.
@router.patch("/me/password", status_code=status.HTTP_200_OK)
async def change_password(
    password_data: ChangePasswordRequest,
    current_user: CurrentUser,
    db: Annotated[AsyncSession, Depends(get_async_db)]
):
    if not verify_password(password_data.current_password, current_user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Current password is incorrect",
        )

    current_user.password_hash = hash_password(password_data.new_password)

    await db.commit()
    return {"message": "Password changed successfully"}



# Get a user account (users can only see their own)
@router.get("/{user_id}", response_model=UserResponse)
async def get_user(
    user_id: int,
    db: Annotated[AsyncSession, Depends(get_async_db)],
    current_user: CurrentUser
):
    if user_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You can only view your own account")
    result = await db.execute(select(models.User).where(models.User.id == user_id))
    user = result.scalars().first()
    if user:
        return user
    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")



# Update a user account (only the fields sent, and only your own account)
@router.patch("/{user_id}", response_model=UserResponse)
async def update_user(
    user_id: int,
    user_data: UserUpdate,
    db: Annotated[AsyncSession, Depends(get_async_db)],
    current_user: CurrentUser
):
    if user_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You can only change your own account")
    result = await db.execute(select(models.User).where(models.User.id == user_id))
    user = result.scalars().first()
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    # An account uses an email or a username, so only the one it signed up with can be changed
    if user_data.username is not None and user.email is not None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="This account uses an email, not a username")
    if user_data.email is not None and user.username is not None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="This account uses a username, not an email")
    if user_data.username is not None and user_data.username != user.username:
        result = await db.execute(select(models.User).where(models.User.username == user_data.username))
        existing_user = result.scalars().first()
        if existing_user:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Username already exists")
    if user_data.email is not None and user_data.email != user.email:
        result = await db.execute(select(models.User).where(models.User.email == user_data.email))
        existing_email = result.scalars().first()
        if existing_email:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Email already exists")
    if user_data.full_name is not None:
        user.full_name = user_data.full_name
    if user_data.username is not None:
        user.username = user_data.username
    if user_data.email is not None:
        user.email = user_data.email
    if user_data.phone_number is not None:
        user.phone_number = user_data.phone_number
    if user_data.diabetes_type is not None:
        user.diabetes_type = user_data.diabetes_type.value
    await db.commit()
    await db.refresh(user)
    return user



# Delete a user account (only your own account)
@router.delete("/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_user(
    user_id: int,
    db: Annotated[AsyncSession, Depends(get_async_db)],
    current_user: CurrentUser
):
    if user_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You can only delete your own account")
    result = await db.execute(select(models.User).where(models.User.id == user_id))
    user = result.scalars().first()
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    await db.delete(user)
    await db.commit()
