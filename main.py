from pathlib import Path
from contextlib import asynccontextmanager
from typing import Annotated
from fastapi import FastAPI, Request, Depends, status
from fastapi.exceptions import RequestValidationError
from fastapi.exception_handlers import (http_exception_handler, request_validation_exception_handler)
from starlette.exceptions import HTTPException as StarletteHTTPException
from fastapi.templating import Jinja2Templates
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select, desc, func
from sqlalchemy.ext.asyncio import AsyncSession
from database import Base, engine, async_engine, get_async_db
from auth import get_current_user
from temperature_limits import MIN_TEMPERATURE, MAX_TEMPERATURE
import models
import asyncio
from routers import alerts, sensor, reading, user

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
    async with async_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    # Startup: start reading the sensor in the background
    app.state.sensor_task = asyncio.create_task(sensor_loop())

    yield

    # Shutdown: stop the sensor loop and release the GPIO pin used by the sensor
    app.state.sensor_task.cancel()
    shutdown_sensor()

    # Shutdown: close the database connections
    await async_engine.dispose()
    engine.dispose()  # the sync engine used by the sensor (sensor.py)


app = FastAPI(lifespan=lifespan)


## Security headers ##
# Added to every response to tell the browser to be stricter
@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    response = await call_next(request)

    # Stops other sites showing our pages inside a frame (clickjacking)
    response.headers["X-Frame-Options"] = "SAMEORIGIN"

    # Stops the browser guessing a file is a different type than we said
    response.headers["X-Content-Type-Options"] = "nosniff"

    # Only sends our site name (not the full address) when following a link to another site
    if "Referrer-Policy" not in response.headers:
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"

    # Once live on HTTPS, browsers always use HTTPS for the site (not on localhost)
    if request.url.hostname not in ("localhost", "127.0.0.1"):
        response.headers["Strict-Transport-Security"] = (
            "max-age=63072000; includeSubDomains"
        )

    return response


app.mount("/media", StaticFiles(directory=str(MEDIA_DIR)), name="media")
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

templates = Jinja2Templates(directory=str(TEMPLATES_DIR))
# Lets every template use the same temperature limits as the alerts
templates.env.globals["MIN_TEMPERATURE"] = MIN_TEMPERATURE
templates.env.globals["MAX_TEMPERATURE"] = MAX_TEMPERATURE

## Routers ##
# API routes that live in the routers folder
app.include_router(alerts.router, prefix="/api/alerts", tags=["alerts"])
# Every sensors route needs a login. Set here so routers/sensor.py itself doesn't need changing.
app.include_router(sensor.router, prefix="/api/sensors", tags=["sensors"], dependencies=[Depends(get_current_user)])
app.include_router(reading.router, prefix="/api/readings", tags=["readings"])
app.include_router(user.router, prefix="/api/user", tags=["user"])


## Web Pages ##
# Home page
@app.get("/", include_in_schema=False, name="home")
async def home(request: Request, db: Annotated[AsyncSession, Depends(get_async_db)]):
    ## Get the current readings
    result = await db.execute(select(models.Reading)
        .order_by(models.Reading.timestamp.asc())
    )
    readings = result.scalars().all()

    ## Get the latest of them readings, if we were able to get readings in the first place
    latest_reading = readings[-1] if readings else None

    ## Create our sensor
    sensor = None

    if latest_reading:
        result = await db.execute(select(models.Sensor).where(models.Sensor.id == latest_reading.sensor_id))
        sensor = result.scalars().first()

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
async def get_readings(request: Request, db: Annotated[AsyncSession, Depends(get_async_db)]):
    result = await db.execute(select(models.Reading)
        .order_by(desc(models.Reading.timestamp))
        .limit(75)
    )
    readings = result.scalars().all()

    return templates.TemplateResponse(
        request,
        "sensor_reading.html", 
        context={"readings": readings}
    )


# Login page (the form itself is sent to /api/user/token by the page's JavaScript)
@app.get("/login", include_in_schema=False, name="login_page")
async def login_page(request: Request):
    return templates.TemplateResponse(request, "login.html", context={"title": "Login"})


# Register page (the form itself is sent to /api/user by the page's JavaScript)
@app.get("/register", include_in_schema=False, name="register_page")
async def register_page(request: Request):
    return templates.TemplateResponse(request, "register.html", context={"title": "Register"})


# Account page (the page's JavaScript loads the user and sends changes to /api/user)
@app.get("/account", include_in_schema=False, name="account_page")
async def account_page(request: Request):
    return templates.TemplateResponse(request, "account.html", context={"title": "Account"})


# How many alerts to list on the alerts page (newest first)
ALERTS_PAGE_LIMIT = 200


# Alerts page
# Shows the high/low alerts saved in the database by check_temperature_limits.
# An alert is "Active" if the temperature has not come back into the safe range since it was recorded.
@app.get("/alerts", include_in_schema=False, name="alerts")
async def get_alerts(request: Request, db: Annotated[AsyncSession, Depends(get_async_db)]):
    High = models.HighTemperatureAlert
    Low = models.LowTemperatureAlert

    # The last time a reading was inside the safe range
    result = await db.execute(select(models.Reading)
        .where(models.Reading.temperature >= MIN_TEMPERATURE)
        .where(models.Reading.temperature <= MAX_TEMPERATURE)
        .order_by(desc(models.Reading.timestamp))
    )
    last_safe_reading = result.scalars().first()
    last_safe_time = last_safe_reading.timestamp if last_safe_reading else None

    def is_active(alert_time):
        return last_safe_time is None or alert_time > last_safe_time

    result = await db.execute(select(High).order_by(desc(High.timestamp)).limit(ALERTS_PAGE_LIMIT))
    high_alerts = result.scalars().all()
    result = await db.execute(select(Low).order_by(desc(Low.timestamp)).limit(ALERTS_PAGE_LIMIT))
    low_alerts = result.scalars().all()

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
    total_high = await db.scalar(select(func.count()).select_from(High))
    total_low = await db.scalar(select(func.count()).select_from(Low))
    total_alerts = total_high + total_low

    if last_safe_time is None:
        active_alerts = total_alerts
    else:
        active_high = await db.scalar(select(func.count()).select_from(High).where(High.timestamp > last_safe_time))
        active_low = await db.scalar(select(func.count()).select_from(Low).where(Low.timestamp > last_safe_time))
        active_alerts = active_high + active_low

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



## Error handlers ##
# API routes (/api/...) still get the normal JSON error, so the JavaScript can read it.
# Web pages get error.html instead of a plain JSON message.
@app.exception_handler(StarletteHTTPException)
async def general_http_exception_handler(request: Request, exception: StarletteHTTPException):
    if request.url.path.startswith("/api"):
        return await http_exception_handler(request, exception)
    message = (
        exception.detail
        if exception.detail
        else "An error occurred. Please check your request and try again"
    )
    return templates.TemplateResponse(
        request,
        "error.html",
        {
            "status_code": exception.status_code,
            "title": exception.status_code,
            "message": message,
        },
        status_code=exception.status_code,
    )


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exception: RequestValidationError):
    if request.url.path.startswith("/api"):
        return await request_validation_exception_handler(request, exception)
    return templates.TemplateResponse(
        request,
        "error.html",
        {
            "status_code": status.HTTP_422_UNPROCESSABLE_CONTENT,
            "title": status.HTTP_422_UNPROCESSABLE_CONTENT,
            "message": "Invalid request. Please check your input and try again",
        },
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
    )
