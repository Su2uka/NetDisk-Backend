"""Isolated ASGI tests. Configure the process before any module builds a client."""

import os
from unittest.mock import AsyncMock

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import Settings

Settings.model_config["env_file"] = None
os.environ.update(
    DATABASE_URL="sqlite+aiosqlite:///:memory:",
    SECRET_KEY="disposable-secret-used-only-by-this-test-process",
    REDIS_URL="redis://127.0.0.1:1/0",
    MINIO_ENDPOINT="127.0.0.1:1",
    MINIO_AUTO_CREATE_BUCKET="false",
    MINIO_ACCESS_KEY="test-access",
    MINIO_SECRET_KEY="test-secret",
    RESEND_API_KEY="",
    TRASH_AUTO_PURGE_ENABLED="false",
    API_V1_STR="/api/v1",
    DB_ECHO="false",
    AWS_EC2_METADATA_DISABLED="true",
    AWS_CONFIG_FILE=os.devnull,
    AWS_SHARED_CREDENTIALS_FILE=os.devnull,
)

from core.database import AsyncSessionLocal, engine, init_models
from core.redis import redis_client
from core.security import create_access_token
from main import app
from models.user import User


@pytest.fixture
async def db():
    # An in-memory database lives for exactly one engine pool lifetime.
    assert engine.url.drivername == "sqlite+aiosqlite" and engine.url.database == ":memory:"
    try:
        await init_models()
        async with AsyncSessionLocal() as session:
            yield session
    finally:
        await engine.dispose()


@pytest.fixture
async def user(db: AsyncSession) -> User:
    alice = User(email="alice@example.com", username="alice", password_hash="unused")
    db.add(alice)
    await db.commit()
    return alice


@pytest.fixture
async def anonymous_client(db):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as connection:
        yield connection


@pytest.fixture
async def client(user: User):
    token = create_access_token({"sub": str(user.id), "token_type": "access"})
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
        headers={"Authorization": f"Bearer {token}"},
    ) as connection:
        yield connection


@pytest.fixture
def cache(monkeypatch):
    items = {}

    async def setex(key, seconds, value):
        assert seconds > 0
        items[key] = value

    async def pop(key):
        return items.pop(key, None)

    monkeypatch.setattr(redis_client, "setex", setex)
    monkeypatch.setattr(redis_client, "get", AsyncMock(side_effect=items.get))
    monkeypatch.setattr(redis_client, "getdel", pop)
    monkeypatch.setattr(redis_client, "delete", pop)
    return items
