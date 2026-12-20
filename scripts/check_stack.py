"""Exercise the real local Docker dependencies in an isolated, disposable Compose project."""

import argparse
import asyncio
from contextlib import contextmanager
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys

import httpx
import uvicorn

from scripts.init_env import GENERATED, ROOT


@contextmanager
def stack():
    project = "aerodrive-check-" + secrets.token_hex(6)
    command = ["docker", "compose", "-p", project, "-f", "docker-compose.yml", "-f", "compose.check.yml"]
    env = dict(os.environ, COMPOSE_DISABLE_ENV_FILE="1", MYSQL_DATABASE="drive_check",
               MYSQL_USER="drive_check", MINIO_ACCESS_KEY="drivecheck")
    for name in ("COMPOSE_ENV_FILES", "COMPOSE_PROFILES", "RESEND_API_KEY", "DATABASE_URL"):
        env.pop(name, None)
    env.update({name: secrets.token_urlsafe(36) for name in GENERATED})

    def compose(*args, capture=False):
        result = subprocess.run([*command, *args], env=env, cwd=ROOT, check=True,
                                stdout=subprocess.PIPE if capture else None, text=True, encoding="utf-8")
        return result.stdout

    config = json.loads(compose("config", "--format", "json", capture=True))
    if config["name"] != project or set(config["services"]) != {"db", "redis", "minio"}:
        raise RuntimeError("Expected an isolated test project")
    for service in config["services"].values():
        volumes, ports = service["volumes"], service["ports"]
        if len(volumes) != 1 or volumes[0]["type"] != "tmpfs":
            raise RuntimeError("Refusing to test with persistent volumes")
        if len(ports) != 1 or ports[0]["host_ip"] != "127.0.0.1" or ports[0].get("published"):
            raise RuntimeError("Test services must use ephemeral loopback ports")

    def address(name, port):
        value = compose("port", name, str(port), capture=True).strip()
        if not value.startswith("127.0.0.1:") or not value.split(":")[-1].isdigit():
            raise RuntimeError("Invalid test port")
        return value

    try:
        compose("up", "-d", "--wait", "--wait-timeout", "100")
        mysql = address("db", 3306)
        redis = address("redis", 6379)
        storage = address("minio", 9000)
        yield dict(
            DATABASE_URL=f"mysql+aiomysql://drive_check:{env['MYSQL_PASSWORD']}@{mysql}/drive_check?charset=utf8mb4",
            REDIS_URL=f"redis://{redis}/0", MINIO_ENDPOINT=storage, MINIO_SECURE="false",
            MINIO_BUCKET="drive-check", MINIO_AUTO_CREATE_BUCKET="true",
            MINIO_ACCESS_KEY=env["MINIO_ACCESS_KEY"], MINIO_SECRET_KEY=env["MINIO_SECRET_KEY"],
            SECRET_KEY=env["SECRET_KEY"], DB_ECHO="false", API_V1_STR="/api/v1",
            TRASH_AUTO_PURGE_ENABLED="false", RESEND_API_KEY="",
            AWS_EC2_METADATA_DISABLED="true", AWS_SHARED_CREDENTIALS_FILE=os.devnull,
            AWS_CONFIG_FILE=os.devnull, NO_PROXY="127.0.0.1,localhost",
        )
    finally:
        compose("down", "--timeout", "5")


async def child(*command, **extra):
    env = dict(os.environ, **extra)
    for name in ("DATABASE_URL", "REDIS_URL", "SECRET_KEY", "MINIO_SECRET_KEY", "RESEND_API_KEY"):
        env.pop(name, None)
    process = await asyncio.create_subprocess_exec(*command, env=env, cwd=ROOT)
    try:
        if await asyncio.wait_for(process.wait(), 120):
            raise RuntimeError(f"Check failed: {Path(command[0]).name}")
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()


async def check_api(base, qt):
    from core.database import AsyncSessionLocal
    from core.redis import redis_client
    from schemas.user import AccountCredentials
    from services.auth_service import auth_service

    async with httpx.AsyncClient(base_url=base, trust_env=False, timeout=15) as api:
        response = await api.get("/health/ready")
        print("Readiness", response.json(), flush=True)
        response.raise_for_status()

    if qt:
        from tests.desktop_check import seed_desktop

        async with AsyncSessionLocal() as db:
            account = AccountCredentials(email="lin+qt@example.com", password="Studio+2026!")
            user = await auth_service.create_account(db, account)
            await seed_desktop(db, user)
        options = dict(AERODRIVE_API_BASE=base + "/api/v1", AERODRIVE_TEST_MULTIPART="1",
                       QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software",
                       QT_ASSUME_STDERR_HAS_CONSOLE="1")
        if os.name == "nt":
            options["QT_QPA_FONTDIR"] = str(Path(os.environ["WINDIR"]) / "Fonts")
        await child(str(qt), **options)
        if await redis_client.dbsize():
            raise RuntimeError("Refresh tokens left behind after Qt logout")

    password = secrets.token_urlsafe(24)
    account = AccountCredentials(email="transfer@example.com", password=password)
    async with AsyncSessionLocal.begin() as db:
        await auth_service.create_account(db, account)
    await child(sys.executable, "-X", "utf8", "-m", "scripts.check_transfers",
                "--base-url", base + "/api/v1", AERODRIVE_CHECK_EMAIL=account.email,
                AERODRIVE_CHECK_PASSWORD=password)
    if await redis_client.dbsize():
        raise RuntimeError("Expected empty Redis after logout")


async def run(qt, mail):
    from main import create_app

    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        base = f"http://127.0.0.1:{listener.getsockname()[1]}"
        server = uvicorn.Server(uvicorn.Config(create_app(), log_level="warning", access_log=False,
                                              lifespan="on", timeout_graceful_shutdown=5))
        task = asyncio.create_task(server.serve(sockets=[listener]))
        try:
            async with asyncio.timeout(35):
                while not server.started:
                    if task.done():
                        await task
                        raise RuntimeError("API failed to start")
                    await asyncio.sleep(0.05)
            await check_api(base, qt)
            if mail:
                from scripts.check_mail import check_mail
                await check_mail(base, mail)
        finally:
            server.should_exit = True
            await task


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--qt", type=Path, help="Optional path to the Qt tst_workspace binary")
    parser.add_argument("--resend-test-env", type=Path,
                        help="Opt in to sending one real registration email to delivered@resend.dev")
    args = parser.parse_args()
    qt = args.qt.resolve(strict=True) if args.qt else None
    mail = args.resend_test_env.resolve(strict=True) if args.resend_test_env else None
    from unittest.mock import patch
    from core.config import Settings

    with stack() as env, patch.dict(os.environ, env), patch.dict(Settings.model_config, env_file=None):
        asyncio.run(run(qt, mail))
    print("Isolated Docker checks passed")


if __name__ == "__main__":
    main()
