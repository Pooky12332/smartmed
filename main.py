from pathlib import Path
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request, Depends
from fastapi.templating import Jinja2Templates
from fastapi.staticfiles import StaticFiles
from sqlalchemy import desc
from sqlalchemy.orm import Session
from database import Base, engine, get_db
from temperature_limits import MIN_TEMPERATURE, MAX_TEMPERATURE
import models
import asyncio
from routers import alerts, sensor, reading, user, login

## REAL SENSOR IMPORT
from sensor import read_and_save, shutdown as shutdown_sensor

    def shutdown_sensor():
        pass

BASE_DIR = Path(__file__).resolve().parent
MEDIA_DIR = BASE_DIR / "media"
STATIC_DIR = BASE_DIR / "static"
TEMPLATES_DIR = BASE_DIR / "templates"

# How often we ask the real sensor for a reading (seconds)
SENSOR_POLL_SECONDS = 5

MEDIA_DIR.mkdir(exist_ok=True)


## Sensor loop ##
# Keeps grabbing data from the real sensor and saving it so the front end can show it
async def sensor_loop():
    while True:
        try:
            # We send the read_and_save to a diffrent thread
            await asyncio.to_thread(read_and_save)

        except Exception as e:
            print(f"[!] Sensor loop error: {e}")

        await asyncio.sleep(SENSOR_POLL_SECONDS)


## Lifespan ##
# Runs once when the app starts (before yield) and once when it stops (after yield)
@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup: create any database tables that don't exist yet
    Base.metadata.create_all(bind=engine)

    # Startup: start reading the sensor in the background
    app.state.sensor_task = asyncio.create_task(sensor_loop())

    yield

    # Shutdown: stop the sensor loop and release the GPIO pin used by the sensor
    app.state.sensor_task.cancel()
    shutdown_sensor()


app = FastAPI(lifespan=lifespan)

app.mount("/media", StaticFiles(directory=str(MEDIA_DIR)), name="media")
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

templates = Jinja2Templates(directory=str(TEMPLATES_DIR))
# Lets every template use the same temperature limits as the alerts
templates.env.globals["MIN_TEMPERATURE"] = MIN_TEMPERATURE
templates.env.globals["MAX_TEMPERATURE"] = MAX_TEMPERATURE

## Routers ##
# API routes that live in the routers folder
app.include_router(alerts.router, prefix="/api/alerts", tags=["alerts"])
app.include_router(sensor.router, prefix="/api/sensors", tags=["sensors"])
app.include_router(reading.router, prefix="/api/readings", tags=["readings"])
app.include_router(user.router, prefix="/api/user", tags=["user"])
app.include_router(login.router, prefix="/api/login", tags=["login"])


## Web Pages ##
# Home page
@app.get("/", include_in_schema=False, name="home")
def home(request: Request, db: Session = Depends(get_db)):
    ## Get the current readings
    readings = (db.query(models.Reading)
        .order_by(models.Reading.timestamp.asc())
        .all()
    )

    ## Get the latest of them readings, if we were able to get readings in the first place
    latest_reading = readings[-1] if readings else None

    ## Create our sensor
    sensor = None

    if latest_reading:
        sensor = db.query(models.Sensor).filter(models.Sensor.id == latest_reading.sensor_id).first()

    ## Setting up the data for the chart
    chart_labels = [
        reading.timestamp.strftime("%H:%M:%S %d/%m/%Y")
        for reading in readings
    ]

    chart_values = [reading.temperature for reading in readings]

    return templates.TemplateResponse(
        request,
        "home.html",
        context={
            "sensor": sensor,
            "readings": readings,
            "latest_reading": latest_reading,
            "temp_min_c": MIN_TEMPERATURE,
            "temp_max_c": MAX_TEMPERATURE,
            "chart_labels": chart_labels,
            "chart_values": chart_values
        }
    )



# Readings page
@app.get("/readings", include_in_schema=False, name="sensor_readings")
def get_readings(request: Request, db: Session = Depends(get_db)):
    readings = (db.query(models.Reading)
        .order_by(desc(models.Reading.timestamp))
        .limit(75)
        .all()
    )

    return templates.TemplateResponse(
        request,
        "sensor_reading.html", 
        context={"readings": readings}
    )


# Login page (the form itself is sent to /api/login by the page's JavaScript)
@app.get("/login", include_in_schema=False, name="login_page")
def login_page(request: Request):
    return templates.TemplateResponse(request, "login.html", context={"title": "Login"})


# Register page (the form itself is sent to /api/user by the page's JavaScript)
@app.get("/register", include_in_schema=False, name="register_page")
def register_page(request: Request):
    return templates.TemplateResponse(request, "register.html", context={"title": "Register"})


# Account page (the page's JavaScript loads the user and sends changes to /api/user)
@app.get("/account", include_in_schema=False, name="account_page")
def account_page(request: Request):
    return templates.TemplateResponse(request, "account.html", context={"title": "Account"})


# How many alerts to list on the alerts page (newest first)
ALERTS_PAGE_LIMIT = 200


# Alerts page
# Shows the high/low alerts saved in the database by check_temperature_limits.
# An alert is "Active" if the temperature has not come back into the safe range since it was recorded.
@app.get("/alerts", include_in_schema=False, name="alerts")
def get_alerts(request: Request, db: Session = Depends(get_db)):
    High = models.HighTemperatureAlert
    Low = models.LowTemperatureAlert

    # The last time a reading was inside the safe range
    last_safe_reading = (
        db.query(models.Reading)
        .filter(models.Reading.temperature >= MIN_TEMPERATURE)
        .filter(models.Reading.temperature <= MAX_TEMPERATURE)
        .order_by(desc(models.Reading.timestamp))
        .first()
    )
    last_safe_time = last_safe_reading.timestamp if last_safe_reading else None

    def is_active(alert_time):
        return last_safe_time is None or alert_time > last_safe_time

    high_alerts = db.query(High).order_by(desc(High.timestamp)).limit(ALERTS_PAGE_LIMIT).all()
    low_alerts = db.query(Low).order_by(desc(Low.timestamp)).limit(ALERTS_PAGE_LIMIT).all()

    alerts = []

    for alert in high_alerts:
        active = is_active(alert.timestamp)
        alerts.append({
            "reading_id": alert.reading_id,
            "temperature": alert.temperature,
            "timestamp": alert.timestamp,
            "type": "Temperature too high",
            "severity": "Critical" if active else "Warning",
            "status": "Active" if active else "Resolved",
            "message": (
                f"{alert.temperature:.2f}°C is {alert.amount_over:.2f}°C above "
                f"the maximum limit of {alert.temperature_limit:g}°C."
            ),
        })

    for alert in low_alerts:
        active = is_active(alert.timestamp)
        alerts.append({
            "reading_id": alert.reading_id,
            "temperature": alert.temperature,
            "timestamp": alert.timestamp,
            "type": "Temperature too low",
            "severity": "Critical" if active else "Warning",
            "status": "Active" if active else "Resolved",
            "message": (
                f"{alert.temperature:.2f}°C is {alert.amount_under:.2f}°C below "
                f"the minimum limit of {alert.temperature_limit:g}°C."
            ),
        })

    alerts.sort(key=lambda alert: (alert["timestamp"], alert["reading_id"]), reverse=True)
    alerts = alerts[:ALERTS_PAGE_LIMIT]

    # Counts cover every saved alert, not just the ones listed
    total_alerts = db.query(High).count() + db.query(Low).count()

    if last_safe_time is None:
        active_alerts = total_alerts
    else:
        active_alerts = (
            db.query(High).filter(High.timestamp > last_safe_time).count()
            + db.query(Low).filter(Low.timestamp > last_safe_time).count()
        )

    return templates.TemplateResponse(
        request,
        "alerts.html",
        context={
            "alerts": alerts,
            "total_alerts": total_alerts,
            "active_alerts": active_alerts,
            "resolved_alerts": total_alerts - active_alerts,
            "temp_min_c": MIN_TEMPERATURE,
            "temp_max_c": MAX_TEMPERATURE,
        },
    )
