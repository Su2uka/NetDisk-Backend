"""Cover a real folder and file lifecycle, replacing only object storage."""

from hashlib import sha256
from unittest.mock import Mock

from core.minio_client import minio_client
from core.security import create_access_token
from models.user import User

FILES = "/api/v1/files"
FAVORITES = "/api/v1/favorites"
ME = "/api/v1/users/me"
SHARES = "/api/v1/shares"


async def test_upload_favorite_restore_and_reclaim_quota(client, monkeypatch):
    put = Mock()
    remove = Mock(return_value=[])
    monkeypatch.setattr(minio_client, "put_object", put)
    monkeypatch.setattr(minio_client, "remove_objects", remove)

    folder = await client.post(f"{FILES}/folder", json={"name": "资料"})
    assert folder.status_code == 201
    parent = folder.json()["data"]["id"]
    content = "会议纪要".encode()
    uploaded = await client.post(
        f"{FILES}/upload",
        files={"file": ("旧文档.txt", content, "text/plain")},
        data={"parent_id": parent, "file_hash": sha256(content).hexdigest()},
    )
    assert uploaded.status_code == 201
    item = uploaded.json()["data"]["id"]
    put.assert_called_once()
    assert (await client.get(ME)).json()["data"]["used_capacity"] == len(content)

    renamed = await client.put(f"{FILES}/{item}/rename", json={"name": "纪要.txt"})
    assert renamed.json()["data"]["name"] == "纪要.txt"
    assert (await client.post(f"{FAVORITES}/add", json={"file_id": item})).status_code == 200
    starred = (await client.get(f"{FAVORITES}/list")).json()["data"]["files"]
    assert [file["id"] for file in starred] == [item]

    trashed = await client.delete(f"{FILES}/{parent}/trash")
    assert trashed.json()["data"]["affected_count"] == 2
    trash = (await client.get(f"{FILES}/trash")).json()["data"]["files"]
    assert [file["id"] for file in trash] == [parent]
    assert (await client.get(FILES + "/list")).json()["data"]["total"] == 0
    assert (await client.get(ME)).json()["data"]["used_capacity"] == len(content)
    remove.assert_not_called()

    await client.post(f"{FILES}/folder", json={"name": "资料"})
    restored = await client.post(f"{FILES}/{parent}/restore")
    assert restored.json()["data"]["was_renamed"] is True
    children = await client.get(f"{FILES}/list", params={"parent_id": parent})
    assert [row["id"] for row in children.json()["data"]["files"]] == [item]
    assert (await client.delete(f"{FILES}/{parent}/permanent")).status_code == 400

    await client.delete(f"{FILES}/{parent}/trash")
    deleted = await client.delete(f"{FILES}/{parent}/permanent")
    assert deleted.json()["data"]["freed_size"] == len(content)
    assert (await client.get(ME)).json()["data"]["used_capacity"] == 0
    remove.assert_called_once()


async def test_rejected_upload_has_no_storage_side_effects(client, db, user, monkeypatch):
    put = Mock()
    monkeypatch.setattr(minio_client, "put_object", put)
    user.total_capacity = 1
    await db.commit()
    response = await client.post(
        f"{FILES}/upload",
        files={"file": ("test.txt", b"too large")},
        data={"file_hash": sha256(b"too large").hexdigest()},
    )
    assert response.status_code == 402
    put.assert_not_called()
    assert (await client.get(FILES + "/list")).json()["data"]["total"] == 0


async def test_sharing_and_revocation_between_accounts(client, anonymous_client, db):
    recipient = User(email="other@example.com", username="other", password_hash="unused")
    db.add(recipient)
    await db.commit()
    access = create_access_token({"token_type": "access", "sub": str(recipient.id)})
    anonymous_client.headers["Authorization"] = f"Bearer {access}"

    created = await client.post(f"{FILES}/folder", json={"name": "共享目录"})
    folder = created.json()["data"]["id"]
    result = await client.post(SHARES, json={"file_id": folder, "need_extract_code": True})
    assert result.status_code == 200
    share = result.json()["data"]
    listing = (await client.get(f"{SHARES}/list")).json()["data"]
    share_id = listing["shares"][0]["id"]
    credentials_url = f"{SHARES}/{share_id}/credentials"
    assert (await anonymous_client.get(credentials_url)).status_code == 403
    assert (await client.get(credentials_url)).json()["data"]["extract_code"] == share["extract_code"]
    verify_url = f"{SHARES}/{share['share_key']}/verify"
    assert (await anonymous_client.post(verify_url, json={})).status_code == 403
    verified = await anonymous_client.post(verify_url, json={"extract_code": share["extract_code"]})
    headers = {"X-Share-Token": verified.json()["data"]["share_token"]}
    received = await anonymous_client.get(f"{SHARES}/files", headers=headers)
    assert received.json()["data"][0]["file_id"] == folder

    assert (await client.post(f"{SHARES}/{share_id}/cancel")).status_code == 200
    assert (await anonymous_client.get(f"{SHARES}/files", headers=headers)).status_code == 403
