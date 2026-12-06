from typing import Annotated
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select, desc
from sqlalchemy.ext.asyncio import AsyncSession
import models
from auth import CurrentUser
from database import get_async_db
from schemas import HighTemperatureAlertResponse, LowTemperatureAlertResponse

## Alerts API ##
# Included in main.py with the prefix /api/alerts
router = APIRouter()


## Temp Limits ##
# Viewing alerts needs a login (current_user), as they are health data
# Get readings that went above the safe limit
@router.get("/high", response_model=list[HighTemperatureAlertResponse])
async def get_high_temperature_alerts(current_user: CurrentUser, db: Annotated[AsyncSession, Depends(get_async_db)]):
    result = await db.execute(select(models.HighTemperatureAlert).order_by(desc(models.HighTemperatureAlert.timestamp)))
    return result.scalars().all()



# Get readings that went below the safe limit
@router.get("/low", response_model=list[LowTemperatureAlertResponse])
async def get_low_temperature_alerts(current_user: CurrentUser, db: Annotated[AsyncSession, Depends(get_async_db)]):
    result = await db.execute(select(models.LowTemperatureAlert).order_by(desc(models.LowTemperatureAlert.timestamp)))
    return result.scalars().all()



## Deleting alerts ##
# Deleting alerts needs a login (current_user)
# Delete a high temperature alert (the reading is kept)
@router.delete("/high/{alert_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_high_temperature_alert(
    alert_id: int,
    db: Annotated[AsyncSession, Depends(get_async_db)],
    current_user: CurrentUser
):
    result = await db.execute(select(models.HighTemperatureAlert).where(models.HighTemperatureAlert.id == alert_id))
    alert = result.scalars().first()
    if not alert:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Alert not found")
    await db.delete(alert)
    await db.commit()



# Delete a low temperature alert (the reading is kept)
@router.delete("/low/{alert_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_low_temperature_alert(
    alert_id: int,
    db: Annotated[AsyncSession, Depends(get_async_db)],
    current_user: CurrentUser
):
    result = await db.execute(select(models.LowTemperatureAlert).where(models.LowTemperatureAlert.id == alert_id))
    alert = result.scalars().first()
    if not alert:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Alert not found")
    await db.delete(alert)
    await db.commit()
