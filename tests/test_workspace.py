"""空间概览与分类详情在同一个用户、同一组文件上应给出一致的结果。"""

from datetime import datetime, timedelta

import pytest

from models.file_nodes import FileNode

OVERVIEW = "/api/v1/workspace/overview"
CATEGORY = "/api/v1/files/by-category"
KEYS = ["image", "document", "video", "audio", "other"]


async def test_requires_login(anonymous_client):
    assert (await anonymous_client.get(OVERVIEW)).status_code == 401


async def test_empty_workspace(client):
    response = await client.get(OVERVIEW)
    assert response.status_code == 200
    assert response.json()["data"] == {
        "folder_count": 0,
        "file_count": 0,
        "trash_bytes": 0,
        "categories": [{"key": key, "count": 0, "bytes": 0} for key in KEYS],
        "recent": [],
        "largest": [],
    }


async def test_totals_match_category_contents_and_exclude_other_users(client, db, user):
    db.add_all([
        FileNode(id=1, user_id=user.id, name="项目", is_folder=True, size=99),
        FileNode(id=2, user_id=user.id, name="已删除", is_folder=True, is_deleted=True, size=77),
        FileNode(id=3, user_id=user.id, name="旧图.jpg", parent_id=2, ext="jpg", is_deleted=True, size=77),
        FileNode(id=4, user_id=user.id + 1, name="私人.jpg", ext="jpg", size=1000),
        FileNode(id=5, user_id=user.id + 1, name="旧档案", is_deleted=True, size=5000),
        FileNode(id=6, user_id=user.id + 1, name="私人目录", is_folder=True),
        FileNode(id=7, user_id=user.id, name="图像.JPEG", parent_id=1, ext="JPEG", size=3),
        FileNode(id=8, user_id=user.id, name="录音.wav", ext="wav", size=4),
        FileNode(id=9, user_id=user.id, name="正文.docx", ext="docx", size=5),
        FileNode(id=10, user_id=user.id, name="视频.mp4", ext="mp4", size=6),
        FileNode(id=11, user_id=user.id, name="无扩展名", ext=None, size=2),
        FileNode(id=12, user_id=user.id, name="空扩展名", ext="", size=0),
        FileNode(id=13, user_id=user.id, name="归档.zip", ext="zip", size=2**33),
    ])
    await db.commit()

    data = (await client.get(OVERVIEW)).json()["data"]
    assert data["file_count"] == 7
    assert data["folder_count"] == 1
    assert data["trash_bytes"] == 77
    assert [group["key"] for group in data["categories"]] == KEYS
    assert [group["count"] for group in data["categories"]] == [1, 1, 1, 1, 3]
    assert [group["bytes"] for group in data["categories"]] == [3, 5, 6, 4, 2**33 + 2]
    for group in data["categories"]:
        response = await client.get(CATEGORY, params={"category": group["key"]})
        files = response.json()["data"]["files"]
        assert len(files) == group["count"]
        assert sum(file["size"] for file in files) == group["bytes"]

    for key in ("recent", "largest"):
        assert {row["id"] for row in data[key]} == set(range(7, 14))
    image = next(row for row in data["recent"] if row["id"] == 7)
    assert set(image) == {"id", "parent_id", "name", "size", "ext", "updated_at"}
    assert image["parent_id"] == 1
    assert image["ext"] == "jpeg"
    assert data["largest"][0]["parent_id"] is None


async def test_rankings_are_stable_and_limited(client, db, user):
    start = datetime(2026, 1, 1)
    for i in range(1, 13):
        db.add(FileNode(
            id=i, user_id=user.id, name=f"{i}.txt", ext="txt",
            size=20 - i // 2, updated_at=start + timedelta(days=i // 2),
        ))
    await db.commit()
    data = (await client.get(OVERVIEW)).json()["data"]
    assert data["file_count"] == 12
    assert [item["id"] for item in data["recent"]] == list(range(12, 2, -1))
    assert data["recent"][0]["updated_at"] == "2026-01-07T00:00:00"
    assert [item["id"] for item in data["largest"]] == [1, 3, 2, 5, 4, 7, 6, 9, 8, 11]


async def test_extension_filter_always_stays_within_category(client, db, user):
    for ext in ["TIFF", "jpg", "mp4", "zip", "docx"]:
        db.add(FileNode(user_id=user.id, name=f"test.{ext}", ext=ext))
    await db.commit()

    async def extensions(category, ext):
        response = await client.get(CATEGORY, params={"category": category, "ext": ext})
        return sorted(row["ext"] for row in response.json()["data"]["files"])

    assert await extensions("image", "other") == ["tiff"]
    assert await extensions("image", "mp4") == []
    assert await extensions("image", "") == ["jpg", "tiff"]
    assert await extensions("document", " .DOCX ") == ["docx"]
    assert await extensions("other", "zip") == ["zip"]
    assert await extensions("other", "docx") == []
    assert (await client.get(CATEGORY, params={"category": "invalid"})).status_code == 400


@pytest.mark.parametrize("path", ["list", "search"])
async def test_folder_first_and_stable_ties_across_pages(path, client, db, user):
    for i in range(1, 7):
        db.add(FileNode(id=i, user_id=user.id, name=f"内容{i}", size=0, is_folder=i in {3, 6}))
    await db.commit()
    params = {"page_size": 3, "sort_by": "size", "order": "desc"}
    if path == "search":
        params["keyword"] = "内容"

    async def page(number):
        response = await client.get(f"/api/v1/files/{path}", params={**params, "page": number})
        data = response.json()["data"]
        return [row["id"] for row in data["files"]], data["total"], data["has_more"]

    assert await page(1) == ([3, 6, 1], 6, True)
    assert await page(2) == ([2, 4, 5], 6, False)
    assert await page(3) == ([], 6, False)


async def test_search_treats_wildcards_as_literal_text(client, db, user):
    for name in ["100%完成", "1000完成", "A_B", "AXB", r"A\B"]:
        db.add(FileNode(user_id=user.id, name=name))
    await db.commit()
    for keyword, expected in [("%", "100%完成"), ("a_b", "A_B"), ("\\", r"A\B")]:
        response = await client.get("/api/v1/files/search", params={"keyword": keyword})
        data = response.json()["data"]
        assert data["total"] == 1
        assert [row["name"] for row in data["files"]] == [expected]
