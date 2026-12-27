"""Tables. The catalogue is seeded once; everything a user owns carries user_id."""
import json
import re
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import JSON, ForeignKey, String, create_engine, event, func, inspect, select, text, update
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

from .config import DATABASE_URL

DATA_DIR = Path(__file__).resolve().parent.parent / "data"

# Neon's pooled connections do not support server-side prepared statements.
_connect_args = {"prepare_threshold": None, "connect_timeout": 10} if DATABASE_URL.startswith("postgresql") else {}
engine = create_engine(DATABASE_URL, pool_pre_ping=True, connect_args=_connect_args)
Session = sessionmaker(engine, expire_on_commit=False)

if engine.dialect.name == "sqlite":  # SQLite has no row locks, so changes take turns from the start
    @event.listens_for(engine, "connect")
    def _manual_begin(connection, _):
        connection.isolation_level = None

    @event.listens_for(engine, "begin")
    def _begin(connection):
        connection.exec_driver_sql("BEGIN IMMEDIATE")


def now() -> datetime:
    """Naive UTC, so SQLite and Postgres behave the same."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Base(DeclarativeBase):
    pass


class Restaurant(Base):
    __tablename__ = "restaurants"
    id: Mapped[str] = mapped_column(String(8), primary_key=True)
    name: Mapped[str]
    city: Mapped[str] = mapped_column(index=True)
    cuisine: Mapped[str]
    description: Mapped[str]  # untrusted text: never returned by any API or tool
    lat: Mapped[float]
    lng: Mapped[float]
    rating: Mapped[float]
    open_hours: Mapped[str]
    is_open: Mapped[bool]
    price_band: Mapped[int]


class Dish(Base):
    __tablename__ = "dishes"
    id: Mapped[str] = mapped_column(String(8), primary_key=True)
    restaurant_id: Mapped[str] = mapped_column(ForeignKey("restaurants.id"), index=True)
    name: Mapped[str]
    veg_type: Mapped[str]
    jain_friendly: Mapped[bool]
    spice_level: Mapped[int]
    allergens: Mapped[list] = mapped_column(JSON)
    price: Mapped[int]
    prep_minutes: Mapped[int]
    rating: Mapped[float]


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str | None] = mapped_column(unique=True)
    password_hash: Mapped[str | None]
    name: Mapped[str] = mapped_column(default="")
    diet: Mapped[str]
    allergens: Mapped[list] = mapped_column(JSON)
    untracked_allergens: Mapped[list] = mapped_column(JSON, default=list)  # e.g. sesame
    budget: Mapped[int]
    taste: Mapped[str] = mapped_column(default="", server_default="")  # "not too spicy": a wish, never a safety rule
    city: Mapped[str]
    address: Mapped[str] = mapped_column(default="")
    lat: Mapped[float]
    lng: Mapped[float]
    is_eval: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = mapped_column(default=now)


class Token(Base):
    __tablename__ = "tokens"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)  # never the raw token
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    kind: Mapped[str]  # "mcp" or "session"
    created_at: Mapped[datetime] = mapped_column(default=now)
    expires_at: Mapped[datetime]


class Cart(Base):
    __tablename__ = "carts"
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), primary_key=True)
    restaurant_id: Mapped[str | None]
    items: Mapped[dict] = mapped_column(JSON, default=dict)  # {dish_id: quantity}
    rules: Mapped[dict] = mapped_column(JSON, default=dict)  # the wish contract, see contract.py
    approval_hash: Mapped[str | None]                        # cart we asked approval for


class Confirmation(Base):
    __tablename__ = "confirmations"
    id: Mapped[str] = mapped_column(String(48), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    cart_hash: Mapped[str]
    expires_at: Mapped[datetime]
    used_at: Mapped[datetime | None]


class Order(Base):
    __tablename__ = "orders"
    id: Mapped[str] = mapped_column(String(16), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    restaurant_id: Mapped[str]
    lines: Mapped[list] = mapped_column(JSON)  # snapshot, so history never changes
    total: Mapped[int]
    address: Mapped[str]
    prep_minutes: Mapped[int]
    eta_minutes: Mapped[int]
    placed_at: Mapped[datetime] = mapped_column(default=now)
    cancelled_at: Mapped[datetime | None]


class Chat(Base):
    """Genie's memory for one user. Plain text only; tool traffic is not kept."""
    __tablename__ = "chats"
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), primary_key=True)
    messages: Mapped[list] = mapped_column(JSON, default=list)  # [{role, content}]
    shown: Mapped[list] = mapped_column(JSON, default=list)     # options from the last search
    pending: Mapped[dict | None] = mapped_column(JSON)          # what a plain "yes" would now mean


class Group(Base):
    """A cart that is open for friends. See group.py."""
    __tablename__ = "group_orders"
    code: Mapped[str] = mapped_column(String(24), primary_key=True)  # the secret in the link
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    opened_at: Mapped[datetime] = mapped_column(default=now)
    closed_at: Mapped[datetime | None]
    order_id: Mapped[str | None]


class GroupMember(Base):
    """One friend, with their own diet, allergies and dishes."""
    __tablename__ = "group_members"
    key_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    code: Mapped[str] = mapped_column(ForeignKey("group_orders.code"), index=True)
    number: Mapped[int]
    name: Mapped[str]  # untrusted text: shown on the user's page, never given to a tool or a model
    diet: Mapped[str]
    allergens: Mapped[list] = mapped_column(JSON)
    untracked: Mapped[list] = mapped_column(JSON)
    items: Mapped[dict] = mapped_column(JSON)  # {dish_id: quantity}
    removed: Mapped[bool] = mapped_column(default=False)


class Reminder(Base):
    """"Ping me when khichdi is available." See reminders.py."""
    __tablename__ = "reminders"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    dish: Mapped[str]  # the words of the dish, e.g. "khichdi"
    created_at: Mapped[datetime] = mapped_column(default=now)


def init_db() -> None:
    """Create tables and load the dataset the first time."""
    with engine.begin() as conn:
        if engine.dialect.name == "postgresql":  # two instances starting together take turns
            conn.execute(text("SELECT pg_advisory_xact_lock(20261226)"))
        Base.metadata.create_all(conn)
        if "taste" not in {c["name"] for c in inspect(conn).get_columns("users")}:  # a database from before this column
            conn.execute(text("ALTER TABLE users ADD COLUMN taste VARCHAR NOT NULL DEFAULT ''"))
            for user_id, saved in conn.execute(select(User.id, User.untracked_allergens)).all():
                # The old reader stored "not allergy but not too spicy" as the allergy "but too spicy".
                real = [a for a in saved or [] if not re.fullmatch(r"(?:but|just|only) too spicy(?: please)?", a)]
                if real != (saved or []):
                    conn.execute(update(User).where(User.id == user_id).values(untracked_allergens=real, taste="not too spicy"))
        if conn.scalar(select(func.count()).select_from(Restaurant)):
            return
        for model, filename in ((Restaurant, "restaurants.json"), (Dish, "dishes.json")):
            rows = json.loads((DATA_DIR / filename).read_text(encoding="utf-8"))
            conn.execute(model.__table__.insert(), rows)
