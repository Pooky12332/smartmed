from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import desc
from sqlalchemy.orm import Session
import models
from database import get_db

## Sensors API ##
# Included in main.py with the prefix /api/sensors
router = APIRouter()


# Sensors endpoint
@router.get("")
def get_sensors(db: Session = Depends(get_db)):
    return db.query(models.Sensor).all()



# Sensors get by id
@router.get("/{sensor_id}/readings")
def get_sensor_readings_by_id(sensor_id: int, db: Session = Depends(get_db)):
    sensor = (db.query(models.Sensor)
        .filter(models.Sensor.id == sensor_id)
        .first()
    )

    if not sensor:
        raise HTTPException(status_code=404, detail="Sensor not found")

    return (db.query(models.Reading)
        .filter(models.Reading.sensor_id == sensor_id)
        .order_by(desc(models.Reading.timestamp))
        .limit(100)
        .all()
    )
