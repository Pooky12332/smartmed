from typing import Annotated
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select, desc
from sqlalchemy.ext.asyncio import AsyncSession
import models
from database import get_async_db

## Sensors API ##
# Included in main.py with the prefix /api/sensors
router = APIRouter()


# Sensors endpoint
@router.get("")
async def get_sensors(db: Annotated[AsyncSession, Depends(get_async_db)]):
    result = await db.execute(select(models.Sensor))
    return result.scalars().all()



# Sensors get by id
@router.get("/{sensor_id}/readings")
async def get_sensor_readings_by_id(sensor_id: int, db: Annotated[AsyncSession, Depends(get_async_db)]):
    result = await db.execute(select(models.Sensor).where(models.Sensor.id == sensor_id))
    sensor = result.scalars().first()

    if not sensor:
        raise HTTPException(status_code=404, detail="Sensor not found")

    result = await db.execute(select(models.Reading)
        .where(models.Reading.sensor_id == sensor_id)
        .order_by(desc(models.Reading.timestamp))
        .limit(100)
    )
    return result.scalars().all()
