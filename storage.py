"""File storage for uploads (ECGs, thrombolysis charts, OMI guide).

STORAGE_BACKEND=local (default) writes under STORAGE_DIR on the server's disk.
STORAGE_BACKEND=s3 uses any S3-compatible bucket (AWS S3, Cloudflare R2, MinIO, ...):
set S3_BUCKET, plus AWS_ACCESS_KEY_ID / AWS_SECRET_ACCESS_KEY / AWS_DEFAULT_REGION,
and S3_ENDPOINT_URL for non-AWS providers.
"""
import mimetypes
import os
from pathlib import Path

BACKEND = os.environ.get("STORAGE_BACKEND", "local").strip().lower()
PREFIX = os.environ.get("APP_STORAGE_PREFIX", "cp_registry").strip().strip("/")
LOCAL_ROOT = Path(os.environ.get("STORAGE_DIR") or Path(__file__).parent / "uploads").resolve()

_s3 = None


def _s3_client():
    global _s3
    if _s3 is None:
        import boto3

        _s3 = boto3.client("s3", endpoint_url=os.environ.get("S3_ENDPOINT_URL") or None)
    return _s3


def _local_path(path):
    target = (LOCAL_ROOT / path).resolve()
    if not target.is_relative_to(LOCAL_ROOT):
        raise ValueError("Invalid storage path")
    return target


def init_storage():
    if BACKEND == "s3":
        _s3_client().head_bucket(Bucket=os.environ["S3_BUCKET"])
    elif BACKEND == "local":
        LOCAL_ROOT.mkdir(parents=True, exist_ok=True)
    else:
        raise ValueError(f"Unknown STORAGE_BACKEND: {BACKEND}")


def put_object(path, data, content_type):
    if BACKEND == "s3":
        _s3_client().put_object(Bucket=os.environ["S3_BUCKET"], Key=path, Body=data, ContentType=content_type)
    else:
        target = _local_path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(target.suffix + ".part")
        tmp.write_bytes(data)
        tmp.replace(target)
    return {"path": path}


def get_object(path):
    if BACKEND == "s3":
        obj = _s3_client().get_object(Bucket=os.environ["S3_BUCKET"], Key=path)
        return obj["Body"].read(), obj.get("ContentType") or "application/octet-stream"
    data = _local_path(path).read_bytes()
    return data, mimetypes.guess_type(path)[0] or "application/octet-stream"
