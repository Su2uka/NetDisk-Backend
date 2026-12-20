"""Run the Qt workflow against a disposable loopback API and in-memory database."""

import asyncio
from datetime import datetime, timedelta
from itertools import count
import os
from pathlib import Path
import socket
from urllib.parse import quote, urlencode

import uvicorn
from fastapi import Request
from fastapi.responses import FileResponse

from core.security import get_password_hash
from main import create_app
from core.minio_client import minio_client
from models.file_nodes import FileNode
from models.share_links import ShareLink


async def test_desktop(db, user, cache, monkeypatch, tmp_path):
    app = create_app()
    objects = {}

    def store(bucket, key, source, size, **kwargs):
        path = tmp_path / str(len(objects))
        path.write_bytes(source.read(size))
        objects[key] = path

    # FileResponse implements the byte ranges used by Qt Multimedia's FFmpeg backend.
    @app.api_route("/test-files/{key:path}", methods=["GET", "HEAD"])
    async def retrieve(key: str, request: Request):
        mime = request.query_params.get("response-content-type", "application/octet-stream")
        return FileResponse(objects[key], media_type=mime)

    monkeypatch.setattr(minio_client, "put_object", store)
    executable = Path(os.environ["AERODRIVE_TEST_EXE"]).resolve(strict=True)
    await seed_desktop(db, user)
    await run_with_test_storage(app, executable, cache, monkeypatch)


async def seed_desktop(db, user):
    """Fixed row IDs are only valid inside a fresh, isolated database."""
    user.username = "林可"
    # Docker accounts receive a remote avatar by default. Keep this test on loopback.
    user.avatar = None
    user.email = "lin+qt@example.com"
    user.password_hash = get_password_hash("Studio+2026!")
    entries = [
        ("工作资料", 0), ("旅行计划", 0), ("摄影作品", 0),
        ("设计系统使用指南.pdf", 7), ("海边的声音.flac", 34),
        ("产品演示.mp4", 1280), ("年度预算.xlsx", 2),
        ("项目归档.zip", 870), ("拍摄手记.docx", 3),
        ("城市漫游.pptx", 45), ("C++ 100%_练习.txt", 1), ("冬日手稿.psd", 665),
    ]
    start = datetime(2026, 12, 12, 10, 50)
    for index, (name, size) in enumerate(entries, 1):
        db.add(FileNode(
            id=index, user_id=user.id, name=name, is_folder=not size,
            ext=name.split(".")[-1] if size else None, size=size * 1024**2,
            parent_id=1 if index == len(entries) else None,
            is_starred=index in (1, 4, 8), updated_at=start - timedelta(hours=index * 3),
        ))
    db.add(FileNode(user_id=user.id, name="旧资料.zip", ext="zip", is_deleted=True,
                    size=201 * 1024**2, deleted_at=start, delete_batch_id="desktop-test"))
    user.used_capacity = (sum(size for _, size in entries) + 201) * 1024**2
    for index in range(54):
        db.add(FileNode(user_id=user.id, name=f"旧版本 {index}.txt", ext="txt", is_deleted=True,
                        size=0, deleted_at=start, delete_batch_id=f"removed-{index}"))
    await db.flush()
    for index in range(55):
        db.add(ShareLink(user_id=user.id, file_id=index % 10 + 1, share_key=f"desktop{index}",
                         view_count=index, is_cancelled=index % 5 == 0))
    await db.commit()


async def run_with_test_storage(app, executable, cache, monkeypatch):
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        revisions = count(1)

        def preview_link(bucket, key, response_headers=None, **kwargs):
            query = urlencode({"revision": next(revisions), **(response_headers or {})})
            return f"http://127.0.0.1:{port}/test-files/{quote(key)}?{query}"

        monkeypatch.setattr(minio_client, "presigned_get_object", preview_link)
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning", lifespan="off"))
        serving = asyncio.create_task(server.serve(sockets=[listener]))
        try:
            for _ in range(500):
                if server.started:
                    break
                if serving.done():
                    await serving
                    raise RuntimeError("Server stopped during startup")
                await asyncio.sleep(0.02)
            assert server.started

            env = dict(os.environ, AERODRIVE_API_BASE=f"http://127.0.0.1:{port}/api/v1",
                       QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software",
                       QT_ASSUME_STDERR_HAS_CONSOLE="1")
            if os.name == "nt":
                env["QT_QPA_FONTDIR"] = str(Path(os.environ["WINDIR"]) / "Fonts")
            child = await asyncio.create_subprocess_exec(executable, env=env)
            try:
                assert await asyncio.wait_for(child.wait(), 60) == 0
                assert not cache
            finally:
                if child.returncode is None:
                    child.kill()
                    await child.wait()
        finally:
            server.should_exit = True
            await serving
