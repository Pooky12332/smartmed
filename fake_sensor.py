import asyncio
import random
from datetime import datetime

from database import SessionLocal
import models
from temperature_limits import check_temperature_limits

## This is another temp file just to provide a fake sensor to call
## We will get rid of this and replae it with the real sensors

def generate_reading():
    db = SessionLocal()

    try:
        sensor = db.query(models.Sensor).filter(
            models.Sensor.name == "Insulin Container Sensor"
        ).first()

        if not sensor:
            return

        latest = (
            db.query(models.Reading)
            .filter(models.Reading.sensor_id == sensor.id)
            .order_by(models.Reading.timestamp.desc())
            .first()
        )

        temperature = latest.temperature if latest else 22.0

        # Simulate small temperature changes
        temperature += random.uniform(-0.2, 0.2)

        # Keep simulated readings within plausible test limits
        # (a little either side of the 15-30°C safe range so alerts can happen)
        temperature = max(10.0, min(35.0, temperature))

        reading = models.Reading(
            sensor_id=sensor.id,
            temperature=round(temperature, 2),
            timestamp=datetime.utcnow()
        )

        # Saves a high/low alert if the reading is outside the safe range, same as the real sensor
        check_temperature_limits(reading)
        db.add(reading)
        db.commit()

    finally:
        db.close()


async def sensor_simulator():
    while True:
        generate_reading()
        await asyncio.sleep(10)
