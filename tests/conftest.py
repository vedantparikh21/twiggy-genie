import os
import tempfile

# Must be set before the app is imported.
# A throwaway SQLite file by default; set TEST_DATABASE_URL to run against Postgres.
os.environ["DATABASE_URL"] = os.getenv("TEST_DATABASE_URL") or f"sqlite:///{tempfile.mkdtemp()}/test.db"

import pytest

from app import accounts
from app.db import init_db


@pytest.fixture(scope="session", autouse=True)
def database():
    init_db()


@pytest.fixture
def make_user():
    def make(**profile):
        profile.setdefault("city", "Bengaluru")
        return accounts.create_user(accounts.Profile(**profile), is_eval=True)
    return make
