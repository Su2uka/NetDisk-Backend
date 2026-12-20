"""Exercise the public authentication flow with the real database and JWT code."""

from unittest.mock import AsyncMock

import bcrypt
import pytest
from sqlalchemy import select

from core.security import create_access_token
from models.user import User
from scripts import create_user
from services.email_service import email_service

AUTH = "/api/v1/auth"
PROFILE = "/api/v1/users/me"


async def test_registration_login_rotation_and_logout(anonymous_client, db, cache, monkeypatch):
    client = anonymous_client
    mail = AsyncMock(return_value=True)
    monkeypatch.setattr(email_service, "send_verification_code", mail)
    email = "member@example.com"
    password = "测试密码" * 8
    assert (await client.post(f"{AUTH}/send-code", json={"email": email})).status_code == 200
    code = mail.await_args.kwargs["code"]
    assert cache[f"register_code:{email}"] == code
    registered = await client.post(
        f"{AUTH}/register", json={"email": email, "code": code, "password": password}
    )
    assert registered.status_code == 201
    assert "password_hash" not in registered.text
    assert f"register_code:{email}" not in cache
    member = await db.scalar(select(User).where(User.email == email))
    assert member.password_hash.startswith("$argon2id$")

    login = await client.post(f"{AUTH}/login", data={"username": email, "password": password})
    assert login.status_code == 200
    tokens = login.json()
    assert tokens["token_type"] == "bearer"
    profile = await client.get(PROFILE, headers={"Authorization": f"Bearer {tokens['access_token']}"})
    assert profile.json()["data"]["email"] == email
    assert "password_hash" not in profile.text

    initial = {"refresh_token": tokens["refresh_token"]}
    rotated = await client.post(f"{AUTH}/refresh", json=initial)
    assert rotated.status_code == 200
    assert (await client.post(f"{AUTH}/refresh", json=initial)).status_code == 401
    current = {"refresh_token": rotated.json()["refresh_token"]}
    assert current != initial
    assert (await client.post(f"{AUTH}/logout", json=current)).json()["data"]["success"]
    assert (await client.post(f"{AUTH}/refresh", json=current)).status_code == 401


async def test_legacy_password_upgrades_only_after_valid_login(anonymous_client, db, user, cache):
    legacy = bcrypt.hashpw(b"old-password", bcrypt.gensalt(rounds=4)).decode()
    user.password_hash = legacy
    await db.commit()
    for password, status in [("incorrect", 401), ("old-password", 200)]:
        login = await anonymous_client.post(
            f"{AUTH}/login", data={"username": user.email, "password": password}
        )
        assert login.status_code == status
        await db.refresh(user)
        if status == 401:
            assert user.password_hash == legacy
        else:
            assert user.password_hash.startswith("$argon2id$")


async def test_disabled_users_cannot_log_in_refresh_or_use_existing_tokens(client, user, db, cache):
    user.status = 0
    await db.commit()
    cache["refresh_token:previous"] = str(user.id)
    assert (await client.get(PROFILE)).status_code == 401
    login = await client.post(f"{AUTH}/login", data={"username": user.email, "password": "unused"})
    assert login.status_code == 401
    refresh = await client.post(f"{AUTH}/refresh", json={"refresh_token": "previous"})
    assert refresh.status_code == 401
    assert not cache


async def test_non_access_token_cannot_load_profile(anonymous_client, user):
    token = create_access_token({"sub": str(user.id), "token_type": "share"})
    result = await anonymous_client.get(PROFILE, headers={"Authorization": f"Bearer {token}"})
    assert result.status_code == 401
    assert result.headers["WWW-Authenticate"] == "Bearer"


async def test_unconfigured_email_does_not_store_a_code(anonymous_client, cache):
    response = await anonymous_client.post(f"{AUTH}/send-code", json={"email": "nobody@example.com"})
    assert response.status_code == 400
    assert not cache


async def test_host_provisioning_creates_a_non_admin_and_refuses_duplicates(db, monkeypatch):
    # Keep the in-memory connection open until the test has inspected the account.
    monkeypatch.setattr(create_user, "engine", AsyncMock())
    credentials = create_user.AccountCredentials(email="owner@example.com", password="private")
    await create_user.provision(credentials)
    account = await db.scalar(select(User).where(User.email == credentials.email))
    assert account.is_admin == 0
    assert account.password_hash.startswith("$argon2id$")
    with pytest.raises(create_user.EmailAlreadyRegisteredError):
        await create_user.provision(credentials)
