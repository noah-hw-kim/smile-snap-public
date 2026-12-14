"""Fixtures for integration tests against a real Postgres (Testcontainers + Alembic).

Requires Docker. Tests fail (not skip) when Docker is unavailable so CI can't
silently pass without running them. Fast unit loop: pytest --ignore=tests/integration
"""

import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool
from testcontainers.community.postgres import PostgresContainer

import database
from db_models import DiaryEntryModel, GenerationJobModel, PhotoModel, UserModel
from dependencies import get_current_user

SERVER_DIR = Path(__file__).resolve().parents[2]

USERS = {
    "a": {"userId": "user-a", "email": "a@example.com", "displayName": "A", "role": "user"},
    "b": {"userId": "user-b", "email": "b@example.com", "displayName": "B", "role": "user"},
    "admin": {"userId": "admin-1", "email": "admin@example.com", "displayName": "Admin", "role": "admin"},
}


@pytest.fixture(scope="session")
def database_url():
    """Start Postgres 18 (matches Neon) once per session and apply the real migrations."""
    with PostgresContainer("postgres:18-alpine", driver=None) as pg:
        # sslmode=disable: normalize_database_url enables SSL otherwise; the container has none.
        url = pg.get_connection_url() + "?sslmode=disable"
        # Subprocess because alembic/env.py calls asyncio.run(), which can't nest in pytest-asyncio's loop.
        subprocess.run(
            [sys.executable, "-m", "alembic", "upgrade", "head"],
            cwd=SERVER_DIR,
            env={**os.environ, "DATABASE_URL": url},
            check=True,
        )
        yield url


@pytest.fixture
async def db_session(database_url):
    clean_url, connect_args = database.normalize_database_url(database_url)
    engine = create_async_engine(clean_url, poolclass=NullPool, connect_args=connect_args)
    async with async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)() as session:
        yield session
    async with engine.begin() as conn:
        await conn.execute(text("TRUNCATE users, photos, diary_entries, generation_jobs CASCADE"))
    await engine.dispose()


@pytest.fixture(autouse=True)
def _no_presigned_urls(monkeypatch):
    """Keep tests from signing URLs with the developer's local AWS profile."""
    monkeypatch.setattr(database, "_generate_presigned_get_url", lambda file_path: None)


@pytest.fixture(scope="session")
def app():
    """The real FastAPI app; Firebase init in main.py is patched out at import time."""
    with patch("firebase_admin.credentials.Certificate"), patch("firebase_admin.initialize_app"):
        import main
    return main.app


@pytest.fixture
async def client(app, db_session):
    async def _get_test_db():
        yield db_session

    app.dependency_overrides[database.get_db] = _get_test_db
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture
def act_as(app):
    """Authenticate requests as "a", "b" or "admin" (only get_current_user is faked)."""

    def _act_as(name: str) -> None:
        app.dependency_overrides[get_current_user] = lambda: USERS[name]

    return _act_as


@pytest.fixture
async def seed(db_session):
    """Users A, B, admin; a photo, an entry and a pending generation job owned by A. Returns their IDs."""
    for u in USERS.values():
        db_session.add(UserModel(user_id=u["userId"], email=u["email"], display_name=u["displayName"], role=u["role"]))
    await db_session.flush()  # users must exist before rows that reference them
    a = USERS["a"]["userId"]
    db_session.add_all(
        [
            PhotoModel(photo_id="photo-a", user_id=a, file_path="user-a/photo-a.png"),
            DiaryEntryModel(entry_id="entry-a", user_id=a, file_path="user-a/photo-a.png", content="A's diary"),
        ]
    )
    await db_session.flush()
    db_session.add(GenerationJobModel(job_id="job-a", user_id=a, photo_id="photo-a", status="pending"))
    await db_session.commit()
    return {"a": a, "b": USERS["b"]["userId"], "a_email": USERS["a"]["email"], "photo": "photo-a", "entry": "entry-a", "job": "job-a"}
