"""仅在本机隔离服务验证真实文件往返。每次运行新增三个测试文件，逻辑容量约 20 MiB。"""

import argparse
from hashlib import sha256
import os
from uuid import uuid4

import httpx


PART_SIZE = 5 * 1024**2
INIT = "/files/multipart/init"


def check(ok: bool, message: str) -> None:
    if not ok:
        raise SystemExit(f"失败 · {message}")


def local_url(value: str) -> httpx.URL:
    url = httpx.URL(value)
    check(url.scheme in {"http", "https"} and url.host in {"127.0.0.1", "::1", "localhost"}
          and not url.userinfo, "只支持本机隔离 API 和本机对象存储")
    return url


def result(response: httpx.Response) -> dict:
    response.raise_for_status()
    body = response.json()
    check(body["code"] == 200, "API 业务状态异常")
    return body["data"]


def download(api: httpx.Client, storage: httpx.Client, file_id: int, expected: bytes) -> None:
    link = result(api.get(f"/files/{file_id}/download_url"))["download_url"]
    actual = storage.get(local_url(link)).raise_for_status().content
    check(len(actual) == len(expected) and sha256(actual).digest() == sha256(expected).digest(),
          "下载文件长度或 SHA-256 不一致")


def send_part(storage: httpx.Client, info: dict, data: bytes) -> dict:
    response = storage.put(local_url(info["url"]), content=data).raise_for_status()
    return {"part_number": info["part_number"], "etag": response.headers["etag"]}


def multipart(api: httpx.Client, storage: httpx.Client, tag: str) -> None:
    data = os.urandom(2 * PART_SIZE)
    request = {
        "file_name": f"分片-{tag}.bin",
        "file_size": len(data),
        "file_hash": sha256(data).hexdigest(),
        "total_parts": 2,
    }
    initial = result(api.post(INIT, json=request))
    upload_id = initial["upload_id"]
    check(upload_id and not initial["completed_parts"]
          and [p["part_number"] for p in initial["presigned_urls"]] == [1, 2], "新分片任务异常")
    first = send_part(storage, initial["presigned_urls"][0], data[:PART_SIZE])

    # 只保留上传标识，重新从服务获取已完成分片和缺失分片的签名地址。
    resumed = result(api.post(INIT, json={**request, "upload_id": upload_id}))
    done, pending = resumed["completed_parts"], resumed["presigned_urls"]
    check(resumed["upload_id"] == upload_id and len(done) == 1 and done[0]["part_number"] == 1
          and done[0]["etag"].strip('"') == first["etag"].strip('"')
          and [p["part_number"] for p in pending] == [2], "续传时分片状态或 ETag 不一致")
    second = send_part(storage, pending[0], data[PART_SIZE:])
    completed = result(api.post("/files/multipart/complete", json={
        "upload_id": upload_id, "parts": [*done, second],
    }))
    download(api, storage, completed["file_id"], data)
    print("通过 · 两片各 5 MiB，第一片后中断并续传，合并后下载校验 SHA-256")

    copy = result(api.post(INIT, json={**request, "file_name": f"秒传-{tag}.bin"}))
    check(copy["status"] == "fast_uploaded" and copy["file_id"] != completed["file_id"]
          and not copy["upload_id"] and not copy["presigned_urls"], "未命中同账号秒传")
    download(api, storage, copy["file_id"], data)
    print("通过 · 同账号秒传并校验副本 SHA-256")


def run(api: httpx.Client, storage: httpx.Client) -> None:
    before = result(api.get("/workspace/overview"))
    used = result(api.get("/users/me"))["used_capacity"]
    tag = uuid4().hex[:12]
    sample = f"AeroDrive 中文 + 空格 {tag}".encode()
    name = f"普通上传 + {tag}.txt"
    uploaded = result(api.post(
        "/files/upload", files={"file": (name, sample, "text/plain")},
        data={"file_hash": sha256(sample).hexdigest()},
    ))
    download(api, storage, uploaded["id"], sample)
    print("通过 · 普通表单上传、中文文件名和下载 SHA-256")
    multipart(api, storage, tag)

    after = result(api.get("/workspace/overview"))
    check(after["file_count"] - before["file_count"] == 3, "工作台文件数量不一致")
    for key, count, size in [("document", 1, len(sample)), ("other", 2, 4 * PART_SIZE)]:
        old, new = [next(c for c in view["categories"] if c["key"] == key) for view in (before, after)]
        check(new["count"] - old["count"] == count and new["bytes"] - old["bytes"] == size,
              f"{key} 分类数量或字节数不一致")
    check(any(f["name"] == name for f in after["recent"]), "最近文件缺少中文文件名")
    growth = result(api.get("/users/me"))["used_capacity"] - used
    check(growth == len(sample) + 4 * PART_SIZE, "逻辑容量增量不一致")
    print(f"通过 · 工作台新增 3 个文件，分类与逻辑容量增量 {growth} 字节一致")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", required=True, help="例如 http://127.0.0.1:8000/api/v1")
    base = local_url(parser.parse_args().base_url)
    check(not base.query and not base.fragment, "API 地址不应含查询参数或片段")
    email = os.getenv("AERODRIVE_CHECK_EMAIL")
    password = os.getenv("AERODRIVE_CHECK_PASSWORD")
    check(email and password, "请设置 AERODRIVE_CHECK_EMAIL 和 AERODRIVE_CHECK_PASSWORD")

    # API 和对象存储不共享认证头、Cookie 或外部代理。
    with (httpx.Client(base_url=base, timeout=60, trust_env=False) as api,
          httpx.Client(timeout=60, trust_env=False) as storage):
        login = api.post("/auth/login", data={"username": email, "password": password})
        initial = login.raise_for_status().json()
        previous = {"refresh_token": initial["refresh_token"]}
        tokens = api.post("/auth/refresh", json=previous).raise_for_status().json()
        current = {"refresh_token": tokens["refresh_token"]}
        try:
            check(current != previous, "登录凭证未轮换")
            check(api.post("/auth/refresh", json=previous).status_code == 401, "旧刷新令牌仍然有效")
            api.headers["Authorization"] = f"Bearer {tokens['access_token']}"
            run(api, storage)
        finally:
            result(api.post("/auth/logout", json=current))
        check(api.post("/auth/refresh", json=current).status_code == 401, "注销后仍可刷新登录")
        print("通过 · Redis 令牌轮换、旧令牌失效和注销")


if __name__ == "__main__":
    try:
        main()
    except httpx.HTTPStatusError as exc:
        # 错误对象的默认文本中可能含有预签名 URL。
        route = exc.request.url.path if "authorization" in exc.request.headers else "认证或对象存储"
        raise SystemExit(f"失败 · {exc.request.method} {route} HTTP {exc.response.status_code}") from None
    except (httpx.HTTPError, httpx.InvalidURL, ValueError, LookupError, TypeError, StopIteration) as exc:
        raise SystemExit(f"失败 · 请求或响应格式异常（{type(exc).__name__}）") from None
