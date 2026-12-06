from fastapi import APIRouter
from auth import CurrentUser
from sensor import start_demo, stop_demo, demo_seconds_left

## Demo API ##
# Included in main.py with the prefix /api/demo
# Makes the Pi act as if the temperature went over the limit (LED, pad, alert)
router = APIRouter()

DEMO_SECONDS = 30


def demo_status():
    left = demo_seconds_left()
    return {"active": left > 0, "seconds_left": round(left)}


# Is the demo running?
@router.get("")
async def get_demo():
    return demo_status()


# Start the fake over-limit reading (needs a login)
@router.post("")
async def start_over_limit_demo(current_user: CurrentUser):
    start_demo(DEMO_SECONDS)
    return demo_status()


# Stop it early (needs a login)
@router.delete("")
async def stop_over_limit_demo(current_user: CurrentUser):
    stop_demo()
    return demo_status()