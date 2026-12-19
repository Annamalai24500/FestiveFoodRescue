from pathlib import Path
from typing import Protocol
from uuid import uuid4

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from backend.config import settings


class ImageStorageError(RuntimeError):
    """An image could not be saved or retrieved from its configured provider."""


class ImageStorage(Protocol):
    def save(self, data: bytes, content_type: str) -> str: ...
    def get_url(self, key: str) -> str: ...


def _image_suffix(content_type: str) -> str:
    try:
        return {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}[content_type]
    except KeyError as exc:
        raise ValueError("Unsupported image content type") from exc


def _validate_key(key: str) -> None:
    if not key or ".." in Path(key).parts or key.startswith(("/", "\\")):
        raise ValueError("Invalid stored image key")


class LocalImageStorage:
    def __init__(self, root: Path | None = None):
        self.root = root or Path(__file__).resolve().parents[1] / "uploads"
        self.root.mkdir(parents=True, exist_ok=True)

    def save(self, data: bytes, content_type: str) -> str:
        key = f"{uuid4().hex}{_image_suffix(content_type)}"
        target = self.root / key
        try:
            target.write_bytes(data)
        except OSError as exc:
            raise ImageStorageError("Could not save the uploaded image locally.") from exc
        return key

    def get_url(self, key: str) -> str:
        _validate_key(key)
        return f"/uploads/{key}"


class S3ImageStorage:
    """Private S3 image storage using the configured AWS SDK profile/credential chain."""

    PRESIGNED_URL_TTL_SECONDS = 300

    def __init__(self, bucket_name: str, region: str, profile_name: str | None = None, client=None):
        if not bucket_name.strip():
            raise ValueError("S3_BUCKET_NAME is required when STORAGE_PROVIDER=s3.")
        self.bucket_name = bucket_name
        self.region = region
        self.profile_name = profile_name or None
        self._s3 = client

    def _client(self):
        if self._s3 is None:
            try:
                session = boto3.Session(profile_name=self.profile_name, region_name=self.region)
                self._s3 = session.client("s3", config=Config(signature_version="s3v4"))
            except (BotoCoreError, ClientError) as exc:
                raise ImageStorageError("Could not initialize the configured AWS profile for S3.") from exc
        return self._s3

    def save(self, data: bytes, content_type: str) -> str:
        key = f"donations/{uuid4().hex}{_image_suffix(content_type)}"
        try:
            self._client().put_object(
                Bucket=self.bucket_name,
                Key=key,
                Body=data,
                ContentType=content_type,
                CacheControl="private, no-store",
            )
        except (BotoCoreError, ClientError) as exc:
            raise ImageStorageError("Could not upload the donation image to S3.") from exc
        return key

    def get_url(self, key: str) -> str:
        _validate_key(key)
        try:
            s3 = self._client()
            s3.head_object(Bucket=self.bucket_name, Key=key)
            return s3.generate_presigned_url(
                "get_object",
                Params={"Bucket": self.bucket_name, "Key": key},
                ExpiresIn=self.PRESIGNED_URL_TTL_SECONDS,
            )
        except (BotoCoreError, ClientError) as exc:
            raise ImageStorageError("Could not create a temporary image access link.") from exc


def create_image_storage() -> ImageStorage:
    provider = settings.storage_provider.strip().lower()
    if provider == "local":
        return LocalImageStorage()
    if provider == "s3":
        return S3ImageStorage(
            bucket_name=settings.s3_bucket_name,
            region=settings.aws_region,
            profile_name=settings.aws_profile,
        )
    raise ValueError("STORAGE_PROVIDER must be either 'local' or 's3'.")


image_storage: ImageStorage = create_image_storage()
