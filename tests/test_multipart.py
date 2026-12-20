from hashlib import sha256
from unittest.mock import Mock
from uuid import UUID

import pytest
from sqlalchemy import select

from core.minio_client import minio_client
from models.file_nodes import FileNode
from models.upload_tasks import UploadTask
from services import multipart_service

UPLOAD = "/api/v1/files/upload"
INIT = "/api/v1/files/multipart/init"
COMPLETE = "/api/v1/files/multipart/complete"
BODY = b"abcdef"
DIGEST = sha256(BODY).hexdigest()
REQUEST = {"file_name": "notes.txt", "file_hash": DIGEST, "file_size": len(BODY), "total_parts": 2}
PARTS = [{"part_number": 2, "etag": "b"}, {"part_number": 1, "etag": "a"}]
FIRST = {"PartNumber": 1, "Size": 4, "ETag": '"a"'}
SECOND = {"PartNumber": 2, "Size": 2, "ETag": '"b"'}


@pytest.fixture
def storage(monkeypatch):
    s3 = Mock()
    s3.create_multipart_upload.side_effect = [{"UploadId": "first"}, {"UploadId": "second"}]
    s3.list_parts.return_value = {"Parts": []}
    s3.generate_presigned_url.return_value = "https://example.invalid/upload"
    monkeypatch.setattr(multipart_service, "s3_client", s3)
    monkeypatch.setattr(minio_client, "put_object", s3.put_object)
    return s3


async def send_file(client, content=BODY):
    return await client.post(
        UPLOAD, files={"file": ("notes.txt", content)}, data={"file_hash": DIGEST.upper()}
    )


async def test_dedup_requires_matching_user_size_and_active_file(client, db, user, storage):
    for owner, size, deleted in [(user.id + 1, 6, False), (user.id, 7, False), (user.id, 6, True)]:
        db.add(FileNode(
            user_id=owner, name="existing.txt", size=size, is_deleted=deleted,
            file_hash=DIGEST, minio_obj_key="not-reusable",
        ))
    await db.commit()
    for upload_id in ("first", "second"):
        result = await client.post(INIT, json=REQUEST)
        assert result.json()["data"]["upload_id"] == upload_id
    first, second = (call.kwargs["Key"] for call in storage.create_multipart_upload.call_args_list)
    assert first != second
    for key in (first, second):
        owner, identifier = key.split("/")
        assert owner == str(user.id)
        assert UUID(identifier).version == 4

    small = await send_file(client)
    key = small.json()["data"]["minio_obj_key"]
    assert key.startswith(f"{user.id}/")
    assert (await send_file(client)).json()["data"]["minio_obj_key"] == key
    storage.put_object.assert_called_once()
    fast = (await client.post(INIT, json=REQUEST)).json()["data"]
    assert fast["status"] == "fast_uploaded"
    assert (await db.get(FileNode, fast["file_id"])).minio_obj_key == key
    assert storage.create_multipart_upload.call_count == 2


async def test_content_is_checked_even_on_dedup_hit(client, db, storage):
    assert (await send_file(client)).status_code == 201
    assert (await send_file(client, b"xxxxxx")).status_code == 400
    assert len((await db.scalars(select(FileNode))).all()) == 1
    storage.put_object.assert_called_once()


async def test_part_limit_rejected_before_contacting_storage(client, storage):
    response = await client.post(INIT, json={**REQUEST, "total_parts": 10_001})
    assert response.status_code == 422
    storage.create_multipart_upload.assert_not_called()


async def test_resume_keeps_original_object_key_and_checks_account(client, user, db, storage):
    legacy_key = f"uploads/{DIGEST}"
    for owner, identifier in [(user.id, "legacy"), (user.id + 1, "foreign")]:
        db.add(UploadTask(**REQUEST, user_id=str(owner), upload_id=identifier, object_key=legacy_key))
    await db.commit()
    # An existing duplicate must not bypass resume authorization.
    await send_file(client)
    assert (await client.post(INIT, json={**REQUEST, "upload_id": "foreign"})).status_code == 400
    assert (await client.post(COMPLETE, json={"upload_id": "foreign", "parts": PARTS})).status_code == 400
    storage.list_parts.assert_not_called()
    storage.list_parts.return_value = {"Parts": [FIRST]}
    result = await client.post(INIT, json={**REQUEST, "upload_id": "legacy"})
    assert result.json()["data"]["completed_parts"] == [{"part_number": 1, "etag": '"a"'}]
    storage.create_multipart_upload.assert_not_called()
    assert storage.list_parts.call_args.kwargs["Key"] == legacy_key
    assert storage.generate_presigned_url.call_args.kwargs["Params"]["Key"] == legacy_key


@pytest.mark.parametrize(("submitted", "stored"), [
    (PARTS[:1], [FIRST, SECOND]),
    (PARTS[:1] * 2, [FIRST, SECOND]),
    (PARTS, [FIRST]),
    (PARTS, [FIRST, {**SECOND, "Size": 3}]),
    (PARTS, [FIRST, {**SECOND, "PartNumber": 3}]),
    (PARTS, [FIRST, {**SECOND, "ETag": "stale"}]),
])
async def test_invalid_completion_preserves_session_and_quota(client, db, storage, submitted, stored):
    await client.post(INIT, json=REQUEST)
    storage.list_parts.return_value = {"Parts": stored}
    result = await client.post(COMPLETE, json={"upload_id": "first", "parts": submitted})
    assert result.status_code == 400
    storage.complete_multipart_upload.assert_not_called()
    assert (await db.scalar(select(UploadTask.upload_id))) == "first"
    assert (await db.scalar(select(FileNode.id))) is None
    assert (await client.get("/api/v1/users/me")).json()["data"]["used_capacity"] == 0


async def test_complete_checks_every_page_then_merges_in_order(client, db, storage):
    await client.post(INIT, json=REQUEST)
    storage.list_parts.side_effect = [
        {"Parts": [FIRST], "IsTruncated": True, "NextPartNumberMarker": 1},
        {"Parts": [SECOND]},
    ]
    response = await client.post(COMPLETE, json={"upload_id": "first", "parts": PARTS})
    assert response.status_code == 200
    assert storage.list_parts.call_args.kwargs["PartNumberMarker"] == 1
    merged = storage.complete_multipart_upload.call_args.kwargs
    assert merged["MultipartUpload"]["Parts"] == [
        {"PartNumber": 1, "ETag": '"a"'}, {"PartNumber": 2, "ETag": '"b"'},
    ]
    assert (await db.scalar(select(UploadTask.upload_id))) is None
    assert (await db.scalar(select(FileNode.minio_obj_key))) == merged["Key"]
    assert (await client.get("/api/v1/users/me")).json()["data"]["used_capacity"] == len(BODY)
