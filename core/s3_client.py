"""S3 兼容客户端（用于 MinIO 分片上传）。"""

import boto3
from botocore.config import Config

from core.config import get_settings

settings = get_settings()


def _build_endpoint_url() -> str:
    """规范化 endpoint，兼容仅填写 host:port 的配置格式。"""
    endpoint = settings.MINIO_ENDPOINT.strip()
    if endpoint.startswith("http://") or endpoint.startswith("https://"):
        return endpoint
    scheme = "https" if settings.MINIO_SECURE else "http"
    return f"{scheme}://{endpoint}"


# MinIO 对 S3 API 兼容，使用 boto3 client 调用 multipart upload / list_parts / presign。
s3_client = boto3.client(
    "s3",
    endpoint_url=_build_endpoint_url(),
    aws_access_key_id=settings.MINIO_ACCESS_KEY,
    aws_secret_access_key=settings.MINIO_SECRET_KEY,
    region_name="us-east-1",
    config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
)
