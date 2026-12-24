import os
import tempfile

# Must be set before the app is imported.
# A throwaway SQLite file by default; set TEST_DATABASE_URL to run against Postgres.
os.environ["DATABASE_URL"] = os.getenv("TEST_DATABASE_URL") or f"sqlite:///{tempfile.mkdtemp()}/test.db"

for key in ("GEMINI_API_KEY", "GROQ_API_KEY"):  # tests never call a real model
    os.environ[key] = ""

import pytest
from sqlalchemy import event

from app import accounts
from app.db import engine, init_db

if engine.dialect.name == "sqlite":
    @event.listens_for(engine, "connect")
    def _fast(connection, _):  # throwaway file: skip waiting for the disk
        connection.execute("PRAGMA synchronous=OFF")
        connection.execute("PRAGMA journal_mode=MEMORY")


@pytest.fixture(scope="session", autouse=True)
def database():
    init_db()


@pytest.fixture
def make_user():
    def make(**profile):
        profile.setdefault("city", "Bengaluru")
        return accounts.create_user(accounts.Profile(**profile), is_eval=True)
    return make
