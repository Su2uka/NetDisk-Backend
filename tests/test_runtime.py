import asyncio
import shutil
from unittest.mock import AsyncMock, Mock

import pytest
from botocore.exceptions import ClientError
from pydantic import ValidationError

import main
from api import health
from core import s3_client
from core.config import Settings
from scripts.init_env import GENERATED, ROOT, initialize


def test_new_environment_matches_compose_and_preserves_existing_files(tmp_path, monkeypatch):
    shutil.copy(ROOT / ".env.example", tmp_path)
    target = initialize(tmp_path)
    original = target.read_bytes()
    with pytest.raises(FileExistsError):
        initialize(tmp_path)
    assert target.read_bytes() == original

    for key in GENERATED | {"DATABASE_URL", "MINIO_AUTO_CREATE_BUCKET"}:
        monkeypatch.delenv(key, raising=False)
    settings = Settings(_env_file=target)
    assert settings.database_url.username == "netdisk_user"
    assert settings.database_url.password == settings.MYSQL_PASSWORD
    assert settings.MINIO_AUTO_CREATE_BUCKET
    assert len({settings.SECRET_KEY, settings.MINIO_SECRET_KEY, settings.MYSQL_PASSWORD}) == 3
    assert settings.SECRET_KEY not in repr(settings)


@pytest.mark.parametrize("invalid", [
    {"SECRET_KEY": "replace-with-a-long-random-secret"},
    {"SECRET_KEY": "short"},
    {"TRASH_RETENTION_DAYS": 0},
    {"TRASH_CLEANUP_INTERVAL_MINUTES": -1},
])
def test_invalid_configuration_fails_early(invalid):
    with pytest.raises(ValidationError):
        Settings(**invalid)


async def test_compatibility_and_readiness(anonymous_client, monkeypatch):
    ping = AsyncMock(return_value=True)
    storage = Mock(return_value=True)
    monkeypatch.setattr(health.redis_client, "ping", ping)
    monkeypatch.setattr(health, "check_bucket", storage)
    assert (await anonymous_client.get("/")).json() == {"message": "NetDisk backend is running"}
    assert (await anonymous_client.get("/health/live")).json() == {"status": "ok"}
    ping.assert_not_called()
    storage.assert_not_called()

    ready = await anonymous_client.get("/health/ready")
    assert ready.status_code == 200
    assert ready.json()["checks"] == {"database": True, "redis": True, "storage": True}
    ping.side_effect = ConnectionError("private redis endpoint")
    storage.side_effect = TimeoutError("private bucket name")
    unavailable = await anonymous_client.get("/health/ready")
    assert unavailable.status_code == 503
    assert unavailable.json() == {
        "status": "unavailable",
        "checks": {"database": True, "redis": False, "storage": False},
    }


def test_bucket_creation_only_on_not_found(monkeypatch):
    create = Mock()
    monkeypatch.setattr(s3_client.s3_client, "create_bucket", create)
    head = Mock()
    monkeypatch.setattr(s3_client.bucket_client, "head_bucket", head)
    s3_client.ensure_bucket()
    create.assert_not_called()
    head.side_effect = ClientError({"ResponseMetadata": {"HTTPStatusCode": 403}}, "HeadBucket")
    with pytest.raises(ClientError):
        s3_client.ensure_bucket()
    create.assert_not_called()
    head.side_effect = ClientError({"ResponseMetadata": {"HTTPStatusCode": 404}}, "HeadBucket")
    s3_client.ensure_bucket()
    create.assert_called_once_with(Bucket=main.settings.MINIO_BUCKET)


async def test_worker_cancelled_before_releasing_connections(monkeypatch):
    started = asyncio.Event()
    events = []

    async def background_task():
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            events.append("worker")

    monkeypatch.setattr(main.settings, "TRASH_AUTO_PURGE_ENABLED", True)
    monkeypatch.setattr(main, "trash_cleanup_worker", background_task)
    monkeypatch.setattr(main, "close_redis", AsyncMock(side_effect=lambda: events.append("redis")))
    app = main.create_app()
    async with app.router.lifespan_context(app):
        await asyncio.wait_for(started.wait(), timeout=1)
    assert events == ["worker", "redis"]


async def test_failed_startup_also_closes_connections(monkeypatch):
    monkeypatch.setattr(main, "init_models", AsyncMock(side_effect=RuntimeError("init failed")))
    monkeypatch.setattr(main, "close_redis", AsyncMock())
    monkeypatch.setattr(main.engine.__class__, "dispose", AsyncMock())
    with pytest.raises(RuntimeError, match="init failed"):
        async with main.lifespan(main.app):
            pytest.fail("application must not start without a database")
    main.close_redis.assert_awaited_once()
    main.engine.dispose.assert_awaited_once()


async def test_validation_does_not_echo_input_or_break_on_value_error(client):
    # A custom Pydantic validator has a non-serializable ValueError in ctx.
    response = await client.post("/api/v1/shares", json={"file_id": 1, "expire_days": 42})
    assert response.status_code == 422
    error, = response.json()["errors"]
    assert set(error) == {"type", "loc", "msg"}
    assert error["loc"] == ["body", "expire_days"]
    private = "a" * 51
    response = await client.post(
        "/api/v1/auth/register",
        json={"email": "test@example.com", "code": "000000", "password": private},
    )
    assert response.status_code == 422
    assert private not in response.text


async def test_openapi_authentication_and_health_contract(anonymous_client):
    response = await anonymous_client.get("/openapi.json")
    assert response.status_code == 200
    schema = response.json()
    assert schema["info"]["version"] == "2.0.0"
    assert "503" in schema["paths"]["/health/ready"]["get"]["responses"]
    oauth = schema["components"]["securitySchemes"]["OAuth2PasswordBearer"]
    assert oauth["flows"]["password"]["tokenUrl"] == "/api/v1/auth/login"
