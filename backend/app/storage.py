"""Where uploaded invoice files live: a local directory in development, a GCS bucket or Postgres when deployed.

Files are stored under their SHA-256, so the same upload twice is stored once and a URI never points at changed
content.
"""

from __future__ import annotations

import asyncio
import re
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from backend.app.settings import Settings

EXTENSIONS = {"application/pdf": ".pdf", "image/png": ".png", "image/jpeg": ".jpg"}
_KEY = re.compile(r"^[0-9a-f]{64}\.(pdf|png|jpg)$")


class FileStorage(Protocol):
    async def put(self, sha256: str, mime_type: str, data: bytes) -> str: ...
    async def get(self, uri: str) -> bytes: ...


def object_key(sha256: str, mime_type: str) -> str:
    return sha256 + EXTENSIONS[mime_type]


def _checked_key(uri: str, scheme: str) -> str:
    """The object key of a URI this storage made. Anything else is refused, so a URI from the database or a
    request can never point outside the upload area.
    """
    if not uri.startswith(scheme):
        raise ValueError(f"not a {scheme} URI")
    key = uri[len(scheme) :]
    if not _KEY.match(key):
        raise ValueError("unexpected object key")
    return key


class LocalFiles:
    scheme = "local://"

    def __init__(self, root: Path) -> None:
        self.root = root

    async def put(self, sha256: str, mime_type: str, data: bytes) -> str:
        key = object_key(sha256, mime_type)
        path = self.root / key
        if not path.exists():
            self.root.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".part")
            await asyncio.to_thread(tmp.write_bytes, data)
            tmp.replace(path)  # atomic: a crash never leaves a half-written file under the final name
        return self.scheme + key

    async def get(self, uri: str) -> bytes:
        return await asyncio.to_thread((self.root / _checked_key(uri, self.scheme)).read_bytes)


class GcsFiles:
    """Uploads in a Google Cloud Storage bucket (Cloud Run). The bucket's lifecycle rule deletes uploads after a
    day; samples are served from the image, not from here.
    """

    scheme = "gs://"

    def __init__(self, bucket: str, prefix: str = "uploads/") -> None:
        from google.cloud import storage  # imported here: the local stack does not need the GCS client

        self.bucket = storage.Client().bucket(bucket)
        self.prefix = prefix

    async def put(self, sha256: str, mime_type: str, data: bytes) -> str:
        key = object_key(sha256, mime_type)
        blob = self.bucket.blob(self.prefix + key)
        if not await asyncio.to_thread(blob.exists):
            await asyncio.to_thread(blob.upload_from_string, data, content_type=mime_type)
        return self.scheme + key

    async def get(self, uri: str) -> bytes:
        blob = self.bucket.blob(self.prefix + _checked_key(uri, self.scheme))
        data: bytes = await asyncio.to_thread(blob.download_as_bytes)
        return data


class PostgresFiles:
    """Uploads in the `stored_files` table. Uploads are capped at a few MB and the demo reset empties the table."""

    scheme = "db://"

    async def put(self, sha256: str, mime_type: str, data: bytes) -> str:
        from sqlalchemy.dialects.postgresql import insert

        from backend.db.engine import session
        from backend.db.models import StoredFileRow

        key = object_key(sha256, mime_type)
        async with session() as s:
            stmt = insert(StoredFileRow).values(key=key, mime_type=mime_type, data=data)
            await s.execute(stmt.on_conflict_do_nothing(index_elements=["key"]))
            await s.commit()
        return self.scheme + key

    async def get(self, uri: str) -> bytes:
        from sqlalchemy import select

        from backend.db.engine import session
        from backend.db.models import StoredFileRow

        key = _checked_key(uri, self.scheme)
        async with session() as s:
            data = (
                await s.execute(select(StoredFileRow.data).where(StoredFileRow.key == key))
            ).scalar_one_or_none()
        if data is None:
            raise FileNotFoundError(key)
        return bytes(data)


def build_storage(settings: Settings) -> FileStorage:
    kind = settings.file_storage
    if kind == "auto":
        kind = "gcs" if settings.gcs_bucket_name else "local"
    if kind == "postgres":
        return PostgresFiles()
    if kind == "gcs":
        if not settings.gcs_bucket_name:
            raise ValueError("FILE_STORAGE=gcs needs GCS_BUCKET_NAME")
        return GcsFiles(settings.gcs_bucket_name)
    return LocalFiles(settings.upload_dir)
