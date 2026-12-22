"""Object storage Protocol with local filesystem and S3/MinIO adapters."""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

from docufoundry.config import StorageConfig


class ObjectStore(Protocol):
    """Minimal immutable object storage interface for raw documents and artifacts."""

    def put_bytes(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> str:
        """Persist bytes under key and return the canonical storage URI."""
        ...

    def get_bytes(self, key: str) -> bytes:
        """Retrieve bytes stored under key. Raises FileNotFoundError if absent."""
        ...

    def exists(self, key: str) -> bool:
        """Return True if key exists in the store."""
        ...

    def uri_for(self, key: str) -> str:
        """Return the canonical URI for key."""
        ...


def _normalize_key(key: str) -> str:
    clean = key.replace("\\", "/").lstrip("/")
    if not clean or ".." in clean.split("/"):
        raise ValueError(f"Invalid object storage key: {key!r}")
    return clean


class LocalObjectStore:
    """Filesystem-backed object store for zero-dependency local development."""

    def __init__(self, root_dir: str | Path) -> None:
        self.root_dir = Path(root_dir).resolve()
        self.root_dir.mkdir(parents=True, exist_ok=True)

    def _path_for(self, key: str) -> Path:
        clean = _normalize_key(key)
        path = (self.root_dir / clean).resolve()
        if not path.is_relative_to(self.root_dir):
            raise ValueError(f"Object key escapes storage root: {key!r}")
        return path

    def put_bytes(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> str:
        _ = content_type
        target = self._path_for(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        # Write atomically via temp file in same directory
        tmp = target.with_suffix(target.suffix + ".tmp")
        tmp.write_bytes(data)
        tmp.replace(target)
        return self.uri_for(key)

    def get_bytes(self, key: str) -> bytes:
        target = self._path_for(key)
        if not target.exists():
            raise FileNotFoundError(f"Object not found in local store: {key}")
        return target.read_bytes()

    def exists(self, key: str) -> bool:
        return self._path_for(key).exists()

    def uri_for(self, key: str) -> str:
        return self._path_for(key).as_uri()


class S3ObjectStore:
    """S3-compatible object store adapter for MinIO and AWS S3."""

    def __init__(
        self,
        bucket: str,
        endpoint_url: str | None = None,
        region: str = "us-east-1",
        access_key: str | None = None,
        secret_key: str | None = None,
    ) -> None:
        try:
            import boto3
            from botocore.exceptions import ClientError
        except ImportError as exc:
            raise RuntimeError(
                "boto3 is required for the S3/MinIO backend. Install with: uv sync --extra s3"
            ) from exc

        self._client_error = ClientError
        self.bucket = bucket
        self._client = boto3.client(
            "s3",
            endpoint_url=endpoint_url,
            region_name=region,
            aws_access_key_id=access_key,
            aws_secret_access_key=secret_key,
        )
        self._ensure_bucket()

    def _ensure_bucket(self) -> None:
        try:
            self._client.head_bucket(Bucket=self.bucket)
        except self._client_error:
            self._client.create_bucket(Bucket=self.bucket)

    def put_bytes(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> str:
        clean = _normalize_key(key)
        self._client.put_object(
            Bucket=self.bucket,
            Key=clean,
            Body=data,
            ContentType=content_type,
        )
        return self.uri_for(clean)

    def get_bytes(self, key: str) -> bytes:
        clean = _normalize_key(key)
        try:
            resp = self._client.get_object(Bucket=self.bucket, Key=clean)
            return resp["Body"].read()
        except self._client_error as exc:
            code = exc.response.get("Error", {}).get("Code", "")
            if code in {"NoSuchKey", "404"}:
                raise FileNotFoundError(f"Object not found in S3 store: {clean}") from exc
            raise

    def exists(self, key: str) -> bool:
        clean = _normalize_key(key)
        try:
            self._client.head_object(Bucket=self.bucket, Key=clean)
            return True
        except self._client_error:
            return False

    def uri_for(self, key: str) -> str:
        clean = _normalize_key(key)
        return f"s3://{self.bucket}/{clean}"


def build_object_store(config: StorageConfig) -> ObjectStore:
    """Construct the configured ObjectStore backend."""
    if config.backend == "s3":
        return S3ObjectStore(
            bucket=config.s3.bucket,
            endpoint_url=config.s3.endpoint_url,
            region=config.s3.region,
            access_key=config.s3.access_key,
            secret_key=config.s3.secret_key,
        )
    return LocalObjectStore(config.local_dir)
