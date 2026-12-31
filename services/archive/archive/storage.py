"""Where the events are kept: a folder on this computer, or an Amazon S3 bucket."""

import asyncio
import os
from pathlib import Path
from typing import Protocol
from urllib.parse import urlparse

import boto3


class Storage(Protocol):
    async def write(self, name: str, content: bytes) -> None:
        """Saves one file. Writing the same name again replaces it."""


class FolderStorage:
    def __init__(self, folder: Path) -> None:
        self._folder = folder

    async def write(self, name: str, content: bytes) -> None:
        await asyncio.to_thread(self._write, self._folder / name, content)

    def _write(self, path: Path, content: bytes) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        # Renaming is one step, so a report that runs right now never reads half a file. Spark
        # skips names that start with a dot.
        unfinished = path.with_name(f".{path.name}")
        unfinished.write_bytes(content)
        os.replace(unfinished, path)


class S3Storage:
    def __init__(self, bucket: str, prefix: str) -> None:
        self._bucket = bucket
        self._prefix = prefix
        self._client = boto3.client("s3")

    async def write(self, name: str, content: bytes) -> None:
        # boto3 blocks, so it gets a thread. S3 shows an object only when it is complete.
        await asyncio.to_thread(
            self._client.put_object,
            Bucket=self._bucket,
            Key=f"{self._prefix}/{name}",
            Body=content,
        )


def create_storage(url: str) -> Storage:
    parts = urlparse(url)
    if parts.scheme == "s3":
        return S3Storage(parts.netloc, parts.path.strip("/"))
    if parts.scheme == "file":
        return FolderStorage(Path(parts.path))
    raise ValueError(f"ARCHIVE_URL has to start with s3:// or file://, this is {url}")
