"""S3 兼容客户端（用于 MinIO 分片上传）。"""

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from core.config import get_settings

settings = get_settings()


def _build_endpoint_url() -> str:
    """规范化 endpoint，兼容仅填写 host:port 的配置格式。"""
    endpoint = settings.MINIO_ENDPOINT.strip()
    if endpoint.startswith("http://") or endpoint.startswith("https://"):
        return endpoint
    scheme = "https" if settings.MINIO_SECURE else "http"
    return f"{scheme}://{endpoint}"


def _build_client(**options):
    return boto3.client(
        "s3",
        endpoint_url=_build_endpoint_url(),
        aws_access_key_id=settings.MINIO_ACCESS_KEY,
        aws_secret_access_key=settings.MINIO_SECRET_KEY,
        region_name="us-east-1",
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"}, **options),
    )


s3_client = _build_client()
# 就绪探测有独立的短超时，避免阻塞分片上传，也避免慢请求占满线程池。
bucket_client = _build_client(connect_timeout=1, read_timeout=1, retries={"total_max_attempts": 1})


def check_bucket() -> bool:
    bucket_client.head_bucket(Bucket=settings.MINIO_BUCKET)
    return True


def ensure_bucket() -> None:
    """仅在显式启用自动建桶且目标桶不存在时写入。"""
    try:
        check_bucket()
        return
    except ClientError as exc:
        if exc.response["ResponseMetadata"]["HTTPStatusCode"] != 404:
            raise

    try:
        s3_client.create_bucket(Bucket=settings.MINIO_BUCKET)
    except ClientError as exc:
        if exc.response["Error"]["Code"] != "BucketAlreadyOwnedByYou":
            raise
