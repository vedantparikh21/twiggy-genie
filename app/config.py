"""Every tunable number lives here, so none is buried in the logic."""
import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env")  # never overrides real variables


def _database_url() -> str:
    url = os.getenv("DATABASE_URL", "sqlite:///twiggy.db")
    # Neon and others hand out postgres:// URLs; SQLAlchemy needs the driver named.
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


DATABASE_URL = _database_url()
SIM_SPEED = float(os.getenv("SIM_SPEED", "4"))  # 4 = one real minute is four order minutes
MINUTES_PER_KM = 3                              # city traffic, about 20 km/h
DEFAULT_BUDGET = 500
LARGE_ORDER_LIMIT = 2000                        # above this we always ask again
CONFIRMATION_TTL_SECONDS = 300
FRIEND_HOURS = 2                                # an order "for a friend" that is never placed ends by itself
GROUP_HOURS = 3                                 # friends can change a group order this long
GROUP_SIZE = 8
MAX_QUANTITY = 20
EVAL_CLOCK_HOUR = 20                            # test-token and guest users always see 8 PM IST
# Public test logins, listed in the README. They hold nothing private and, like guests, always see 8 PM.
DEMO_PASSWORD = "wish-granted"
DEMO_LOGINS = {"veg@twiggy.example": {"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500},
               "jain@twiggy.example": {"diet": "jain", "allergens": [], "city": "Mumbai", "budget": 500}}
COOKIE_SECURE = os.getenv("COOKIE_SECURE", "false").lower() == "true"
