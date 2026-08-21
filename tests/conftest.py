"""
Shared pytest fixtures.

A session-scoped fixture rebuilds a clean, seeded database once before any
test runs, so the suite is deterministic and does not depend on whatever
state the developer's database happens to be in.
"""
import os
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


@pytest.fixture(scope="session", autouse=True)
def fresh_database():
    """Recreate and seed the database once for the whole test session."""
    subprocess.run([sys.executable, "init_db.py"], cwd=ROOT, check=True)


@pytest.fixture()
def app():
    from app import app as flask_app
    flask_app.config["TESTING"] = True
    return flask_app


@pytest.fixture()
def client(app):
    return app.test_client()


@pytest.fixture()
def login():
    """Returns a helper: login(client, username, password)."""
    def _login(client, username, password):
        return client.post(
            "/login", data={"username": username, "password": password}
        )
    return _login


@pytest.fixture()
def admin(client, login):
    login(client, "admin", "admin123")
    return client
