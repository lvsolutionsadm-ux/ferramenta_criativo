"""Armazenamento de arquivos: disco local ou S3 (compatível com R2/MinIO)."""
from __future__ import annotations

import shutil
from pathlib import Path
from typing import Protocol

from .config import get_settings


class Storage(Protocol):
    def put_file(self, local_path: Path, key: str) -> str: ...
    def get_file(self, key: str, local_path: Path) -> Path: ...
    def exists(self, key: str) -> bool: ...
    def url(self, key: str, expires: int = 3600) -> str: ...
    def delete_prefix(self, prefix: str) -> None: ...
    def size(self, key: str) -> int | None: ...


class LocalStorage:
    def __init__(self, root: Path):
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)

    def path(self, key: str) -> Path:
        p = (self.root / key).resolve()
        if self.root.resolve() not in p.parents:
            raise ValueError("chave de armazenamento inválida")
        return p

    def put_file(self, local_path: Path, key: str) -> str:
        dest = self.path(key)
        dest.parent.mkdir(parents=True, exist_ok=True)
        if Path(local_path).resolve() != dest:
            shutil.copyfile(local_path, dest)
        return key

    def get_file(self, key: str, local_path: Path) -> Path:
        src = self.path(key)
        if not src.exists():
            raise FileNotFoundError(key)
        local_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, local_path)
        return local_path

    def exists(self, key: str) -> bool:
        return self.path(key).exists()

    def url(self, key: str, expires: int = 3600) -> str:
        return f"/files/{key}"

    def delete_prefix(self, prefix: str) -> None:
        p = self.path(prefix.rstrip("/"))
        if p.is_dir():
            shutil.rmtree(p, ignore_errors=True)
        elif p.exists():
            p.unlink()

    def size(self, key: str) -> int | None:
        p = self.path(key)
        return p.stat().st_size if p.exists() else None


class S3Storage:
    def __init__(self, bucket: str):
        import boto3  # dependência opcional: pip install .[s3]

        self.bucket = bucket
        self.client = boto3.client("s3")

    def put_file(self, local_path: Path, key: str) -> str:
        self.client.upload_file(str(local_path), self.bucket, key)
        return key

    def get_file(self, key: str, local_path: Path) -> Path:
        local_path.parent.mkdir(parents=True, exist_ok=True)
        self.client.download_file(self.bucket, key, str(local_path))
        return local_path

    def exists(self, key: str) -> bool:
        try:
            self.client.head_object(Bucket=self.bucket, Key=key)
            return True
        except Exception:
            return False

    def delete_prefix(self, prefix: str) -> None:
        resp = self.client.list_objects_v2(Bucket=self.bucket, Prefix=prefix.rstrip("/") + "/")
        for obj in resp.get("Contents", []):
            self.client.delete_object(Bucket=self.bucket, Key=obj["Key"])

    def size(self, key: str) -> int | None:
        try:
            return int(self.client.head_object(Bucket=self.bucket, Key=key)["ContentLength"])
        except Exception:
            return None

    def url(self, key: str, expires: int = 3600) -> str:
        return self.client.generate_presigned_url(
            "get_object", Params={"Bucket": self.bucket, "Key": key}, ExpiresIn=expires
        )


def get_storage() -> Storage:
    s = get_settings()
    if s.storage_backend == "s3":
        return S3Storage(s.s3_bucket)
    return LocalStorage(s.storage_root)
