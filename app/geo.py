"""Distance, delivery time and opening hours."""
import math
from datetime import datetime, timedelta, timezone

from .config import EVAL_CLOCK_HOUR, MINUTES_PER_KM

IST = timezone(timedelta(hours=5, minutes=30))


def distance_km(lat1, lng1, lat2, lng2) -> float:
    p = math.pi / 180
    h = (math.sin((lat2 - lat1) * p / 2) ** 2
         + math.cos(lat1 * p) * math.cos(lat2 * p) * math.sin((lng2 - lng1) * p / 2) ** 2)
    return 12742 * math.asin(math.sqrt(h))


def travel_minutes(restaurant, user) -> int:
    return math.ceil(distance_km(restaurant.lat, restaurant.lng, user.lat, user.lng) * MINUTES_PER_KM)


def clock_for(user) -> datetime:
    """Real IST for people. A fixed evening for test users, so tests give the
    same result at any time of day (documented in the README)."""
    current = datetime.now(IST)
    return current.replace(hour=EVAL_CLOCK_HOUR, minute=0) if user.is_eval else current


def clock_text(user) -> str:
    return clock_for(user).strftime("%I:%M %p").lstrip("0")


def within_hours(open_hours: str, when: datetime) -> bool:
    start, end = (int(h) * 60 + int(m) for h, m in (part.split(":") for part in open_hours.split("-")))
    minute = when.hour * 60 + when.minute
    if start <= end:
        return start <= minute < end
    return minute >= start or minute < end  # runs past midnight, e.g. 18:00-02:00


def minutes_until_open(restaurant, user) -> int:
    when, (hour, minute) = clock_for(user), map(int, restaurant.open_hours.split("-")[0].split(":"))
    return (hour * 60 + minute - when.hour * 60 - when.minute) % 1440


def opening_time(restaurant) -> str:
    hour, minute = map(int, restaurant.open_hours.split("-")[0].split(":"))
    return f"{hour % 12 or 12}{f':{minute:02}' if minute else ''} {'AM' if hour < 12 else 'PM'}"


def open_now(restaurant, user) -> bool:
    return restaurant.is_open and within_hours(restaurant.open_hours, clock_for(user))
