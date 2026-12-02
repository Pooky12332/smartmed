from typing import Annotated
from datetime import datetime
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select, desc
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
import models
from auth import get_current_user
from database import get_async_db
from schemas import ReadingCreate, ReadingResponse, ReadingUpdate
from temperature_limits import check_temperature_limits

## Readings API ##
# Included in main.py with the prefix /api/readings
router = APIRouter()


# Finds a reading with its alerts already loaded.
# check_temperature_limits changes the alerts, and an async session can't load them later on its own.
async def get_reading_with_alerts(db: AsyncSession, reading_id: int):
    result = await db.execute(select(models.Reading)
        .where(models.Reading.id == reading_id)
        .options(
            selectinload(models.Reading.high_temperature_alerts),
            selectinload(models.Reading.low_temperature_alerts)
        )
    )
    return result.scalars().first()


# Readings endpoint
@router.get("")
async def get_sensor_readings(db: Annotated[AsyncSession, Depends(get_async_db)]):
    result = await db.execute(select(models.Reading)
        .order_by(desc(models.Reading.timestamp))
        .limit(100)
    )
    return result.scalars().all()



## Dealing With Readings ##
# Adding, updating and deleting readings needs a login (current_user)
# Add a reading (pass a timestamp to fill in a reading that was missed)
@router.post("", response_model=ReadingResponse, status_code=status.HTTP_201_CREATED)
async def create_reading(
    reading: ReadingCreate,
    db: Annotated[AsyncSession, Depends(get_async_db)],
    current_user: Annotated[models.User, Depends(get_current_user)]
):
    result = await db.execute(select(models.Sensor).where(models.Sensor.id == reading.sensor_id))
    sensor = result.scalars().first()

    if not sensor:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sensor not found")

    new_reading = models.Reading(
        sensor_id = reading.sensor_id,
        temperature = reading.temperature,
        timestamp = reading.timestamp or datetime.utcnow()
    )

    check_temperature_limits(new_reading)
    db.add(new_reading)
    await db.commit()
    await db.refresh(new_reading)
    return new_reading



# Update a reading (all fields)
@router.put("/{reading_id}", response_model=ReadingResponse)
async def update_reading_full(
    reading_id: int,
    reading_data: ReadingCreate,
    db: Annotated[AsyncSession, Depends(get_async_db)],
    current_user: Annotated[models.User, Depends(get_current_user)]
):
    reading = await get_reading_with_alerts(db, reading_id)

    if not reading:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Reading not found")

    if reading_data.sensor_id != reading.sensor_id:
        result = await db.execute(select(models.Sensor).where(models.Sensor.id == reading_data.sensor_id))
        sensor = result.scalars().first()

        if not sensor:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sensor not found")

    reading.sensor_id = reading_data.sensor_id
    reading.temperature = reading_data.temperature

    if reading_data.timestamp is not None:
        reading.timestamp = reading_data.timestamp

    check_temperature_limits(reading)
    await db.commit()
    await db.refresh(reading)

    return reading



# Update a reading (only the fields sent)
@router.patch("/{reading_id}", response_model=ReadingResponse)
async def update_reading_partial(
    reading_id: int,
    reading_data: ReadingUpdate,
    db: Annotated[AsyncSession, Depends(get_async_db)],
    current_user: Annotated[models.User, Depends(get_current_user)]
):
    reading = await get_reading_with_alerts(db, reading_id)

    if not reading:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Reading not found")

    update_data = reading_data.model_dump(exclude_unset=True)

    for field, value in update_data.items():
        setattr(reading, field, value)

    check_temperature_limits(reading)
    await db.commit()
    await db.refresh(reading)

    return reading



# Delete a reading
@router.delete("/{reading_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_reading(
    reading_id: int,
    db: Annotated[AsyncSession, Depends(get_async_db)],
    current_user: Annotated[models.User, Depends(get_current_user)]
):
    result = await db.execute(select(models.Reading).where(models.Reading.id == reading_id))
    reading = result.scalars().first()

    if not reading:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Reading not found")

    await db.delete(reading)
    await db.commit()
