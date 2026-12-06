# real_sensor.py
import threading
import time
from datetime import datetime

import adafruit_dht
import board
import digitalio

from database import SessionLocal
import models
from temperature_limits import check_temperature_limits, MIN_TEMPERATURE, MAX_TEMPERATURE


PIN = board.D4
LED_PIN = board.D17
PAD_PIN = board.D27          # MOSFET gate for the warming/cooling pad
MIN_INTERVAL = 2.0  # DHT11 datasheet minimum

## Pad settings (the 5V 3.1A supply can't run the pad continuously)
PAD_ON_SECONDS = 2.0         # how long each burst lasts
PAD_COOLDOWN_SECONDS = 20.0  # minimum rest between bursts
PAD_ON_WHEN_HIGH = True      # pulse when the reading is above MAX_TEMPERATURE
PAD_ON_WHEN_LOW = False      # pulse when the reading is below MIN_TEMPERATURE

## Demo mode: while active, readings are faked to be over the limit
DEMO_OVER_BY = 3.0           # how many °C over MAX_TEMPERATURE the fake reading is
demo_until = 0.0             # monotonic time the demo ends (0 = not running)

device = None
led = None
pad = None
lock = threading.Lock()      # DHT11 isn't thread-safe
pad_lock = threading.Lock()  # protects the pad pin and its timer
pad_timer = None
pad_next_allowed = 0.0       # earliest time (monotonic) the next burst may start
last_read_at = 0.0


def _get_device():
    global device

    if device is None:
        device = adafruit_dht.DHT11(PIN)
    return device


def set_led(on):
    ## Turn the warning LED on or off
    global led

    with lock:
        try:
            if led is None:
                led = digitalio.DigitalInOut(LED_PIN)
                led.direction = digitalio.Direction.OUTPUT

            led.value = on

        except Exception as e:
            print(f"[!] LED error: {e}")


def _pad_off():
    ## Turn the pad off and cancel any pending timer. Caller must hold pad_lock.
    global pad_timer

    if pad_timer is not None:
        pad_timer.cancel()
        pad_timer = None

    if pad is not None:
        try:
            pad.value = False
        except Exception as e:
            print(f"[!] Pad error: {e}")


def _pad_timer_done():
    with pad_lock:
        _pad_off()


def pulse_pad():
    ## Turn the pad on for PAD_ON_SECONDS, then off. Does nothing if a burst is
    ## already running or the cooldown hasn't finished.
    global pad, pad_timer, pad_next_allowed

    with pad_lock:
        now = time.monotonic()

        if pad_timer is not None or now < pad_next_allowed:
            return

        try:
            if pad is None:
                pad = digitalio.DigitalInOut(PAD_PIN)
                pad.direction = digitalio.Direction.OUTPUT
                pad.value = False

            pad.value = True

        except Exception as e:
            print(f"[!] Pad error: {e}")
            return

        pad_next_allowed = now + PAD_ON_SECONDS + PAD_COOLDOWN_SECONDS

        ## The timer turns the pad off even if no other reading comes in
        pad_timer = threading.Timer(PAD_ON_SECONDS, _pad_timer_done)
        pad_timer.daemon = True
        pad_timer.start()

        print(f"[+] Pad on for {PAD_ON_SECONDS}s")


def start_demo(seconds):
    ## Fake an over-limit temperature for this many seconds
    global demo_until
    demo_until = time.monotonic() + seconds


def stop_demo():
    global demo_until
    demo_until = 0.0


def demo_seconds_left():
    return max(0.0, demo_until - time.monotonic())


def read_temperature():
    ## Blocking read. Returns temperature (°C) or None (throttled, or read error).
    global last_read_at

    with lock:
        now = time.monotonic()

        if now - last_read_at < MIN_INTERVAL:
            return None

        last_read_at = now

        try:
            return _get_device().temperature

        except RuntimeError as e:
            print(f"[!] DHT11 read error: {e}")
            return None

        except Exception as e:
            print(f"[!] DHT11 fatal error, resetting device: {e}")
            global device

            try:
                device.exit()
            except Exception:
                pass

            device = None
            return None


def read_and_save():
    ## Read the live sensor and persist a Reading. Returns the Reading or None.
    if demo_seconds_left() > 0:
        temp = MAX_TEMPERATURE + DEMO_OVER_BY
    else:
        temp = read_temperature()

        if temp is None:
            return None

    set_led(temp > MAX_TEMPERATURE)

    ## Short burst on the pad when the reading is out of range
    if (PAD_ON_WHEN_HIGH and temp > MAX_TEMPERATURE) or (PAD_ON_WHEN_LOW and temp < MIN_TEMPERATURE):
        pulse_pad()

    db = SessionLocal()

    ## Save the readings to the database for reading
    try:
        sensor = db.query(models.Sensor).order_by(models.Sensor.id.asc()).first()

        if not sensor:
            print("[!] No Sensor row in DB; cannot store reading")
            return None

        ## Set up the reading for the database
        reading = models.Reading(
            sensor_id=sensor.id,
            temperature=temp,
            timestamp=datetime.utcnow(),
        )

        ## Actually sending the data to the database
        check_temperature_limits(reading)
        db.add(reading)
        db.commit()
        db.refresh(reading)

        return reading

    except Exception as e:
        db.rollback()
        print(f"[!] Failed to save reading: {e}")
        return None

    finally:
        db.close()


def shutdown():
    ## Release the GPIO pins. Call from app shutdown.
    global device, led, pad

    ## Pad first, so it is never left on
    with pad_lock:
        _pad_off()

        if pad is not None:
            try:
                pad.deinit()
            except Exception:
                pass

            pad = None

    with lock:
        if device is not None:
            try:
                device.exit()

            except Exception:
                pass

            device = None

        if led is not None:
            try:
                led.value = False
                led.deinit()

            except Exception:
                pass

            led = None