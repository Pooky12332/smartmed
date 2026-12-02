from typing import Annotated
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session
import models
from auth import hash_password, get_current_user
from database import get_db
from schemas import UserCreate, UserResponse, UserUpdate

## Users API ##
# Included in main.py with the prefix /api/user
router = APIRouter()


# Create a user account
@router.post("", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
def create_user(user: UserCreate, db: Annotated[Session, Depends(get_db)]):
    if user.username is not None:
        result = db.execute(select(models.User).where(models.User.username == user.username))
        existing_user = result.scalars().first()
        if existing_user:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Username already exists")
    if user.email is not None:
        result = db.execute(select(models.User).where(models.User.email == user.email))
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
    db.commit()
    db.refresh(new_user)
    return new_user



# Get a user account (users can only see their own)
@router.get("/{user_id}", response_model=UserResponse)
def get_user(
    user_id: int,
    db: Annotated[Session, Depends(get_db)],
    current_user: Annotated[models.User, Depends(get_current_user)]
):
    if user_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You can only view your own account")
    result = db.execute(select(models.User).where(models.User.id == user_id))
    user = result.scalars().first()
    if user:
        return user
    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")



# Update a user account (only the fields sent, and only your own account)
@router.patch("/{user_id}", response_model=UserResponse)
def update_user(
    user_id: int,
    user_data: UserUpdate,
    db: Annotated[Session, Depends(get_db)],
    current_user: Annotated[models.User, Depends(get_current_user)]
):
    if user_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You can only change your own account")
    result = db.execute(select(models.User).where(models.User.id == user_id))
    user = result.scalars().first()
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    # An account uses an email or a username, so only the one it signed up with can be changed
    if user_data.username is not None and user.email is not None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="This account uses an email, not a username")
    if user_data.email is not None and user.username is not None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="This account uses a username, not an email")
    if user_data.username is not None and user_data.username != user.username:
        result = db.execute(select(models.User).where(models.User.username == user_data.username))
        existing_user = result.scalars().first()
        if existing_user:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Username already exists")
    if user_data.email is not None and user_data.email != user.email:
        result = db.execute(select(models.User).where(models.User.email == user_data.email))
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
    if user_data.password is not None:
        user.password_hash = hash_password(user_data.password)
    db.commit()
    db.refresh(user)
    return user



# Delete a user account (only your own account)
@router.delete("/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_user(
    user_id: int,
    db: Annotated[Session, Depends(get_db)],
    current_user: Annotated[models.User, Depends(get_current_user)]
):
    if user_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You can only delete your own account")
    result = db.execute(select(models.User).where(models.User.id == user_id))
    user = result.scalars().first()
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    db.delete(user)
    db.commit()
