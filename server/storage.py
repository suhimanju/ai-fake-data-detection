"""
Where files live. The detection engine always works on files on the local disk; the storage
back-end decides where the master copy is kept.

  local - the project folders on this computer are the master copy (default, for a laptop):
            data/raw/<task>/            datasets (train, sample, test)
            workspace/projects/<id>/    project files
            outputs/runs/<run id>/      prediction runs
            outputs/reports/YYYY/MM/DD/ exported reports
  s3    - an S3-compatible object store (AWS S3, MinIO, Wasabi, Cloudflare R2, ...) is the master
          copy under the same keys (with an optional prefix). Files are downloaded to the local
          working copy before a job and results are uploaded after it.

Keys always use forward slashes and are relative to the project folder, e.g.
"data/raw/train/train_part_1.zip".
"""
from __future__ import annotations

import shutil
from functools import lru_cache
from pathlib import Path

from aivd.config import PROJECT_DIR

from .config import get_server_settings


def key_of(path: Path) -> str:
    return Path(path).resolve().relative_to(PROJECT_DIR.resolve()).as_posix()


class LocalStorage:
    name = "local"

    def __init__(self, root: Path = PROJECT_DIR):
        self.root = root

    def local(self, key: str) -> Path:
        return self.root / key

    def put_file(self, local_path: Path, key: str | None = None) -> str:
        key = key or key_of(local_path)
        dest = self.local(key)
        if Path(local_path).resolve() != dest.resolve():
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(local_path, dest)
        return key

    def ensure_local(self, key: str) -> Path:
        return self.local(key)

    def list(self, prefix: str) -> list[dict]:
        base = self.local(prefix)
        if not base.exists():
            return []
        out = []
        for p in sorted(base.rglob("*")):
            if p.is_file() and p.name != ".keep" and not p.name.endswith(".part"):
                st = p.stat()
                out.append({"key": key_of(p), "size": st.st_size, "modified": st.st_mtime})
        return out

    def delete(self, key: str):
        p = self.local(key)
        if p.is_file():
            p.unlink()

    def delete_prefix(self, prefix: str):
        p = self.local(prefix)
        if p.is_dir():
            shutil.rmtree(p)

    def sync_down(self, prefix: str) -> int:
        return 0

    def sync_up(self, local_dir: Path) -> int:
        return 0

    def describe(self) -> dict:
        return {"backend": "local", "location": str(self.root)}


class S3Storage(LocalStorage):
    name = "s3"

    def __init__(self, bucket: str, prefix: str = "", region: str | None = None, endpoint: str | None = None,
                 client=None):
        super().__init__(PROJECT_DIR)
        if client is None:
            import boto3
            client = boto3.client("s3", region_name=region, endpoint_url=endpoint)
        self.s3, self.bucket, self.prefix, self.endpoint = client, bucket, prefix.strip("/"), endpoint
        self.prefix = self.prefix + "/" if self.prefix else ""

    def _k(self, key: str) -> str:
        return self.prefix + key

    def put_file(self, local_path: Path, key: str | None = None) -> str:
        key = super().put_file(local_path, key)          # keep the local working copy too
        self.s3.upload_file(str(self.local(key)), self.bucket, self._k(key))   # multipart for big files
        return key

    def ensure_local(self, key: str) -> Path:
        dest = self.local(key)
        head = self.s3.head_object(Bucket=self.bucket, Key=self._k(key))
        if not dest.exists() or dest.stat().st_size != head["ContentLength"]:
            dest.parent.mkdir(parents=True, exist_ok=True)
            self.s3.download_file(self.bucket, self._k(key), str(dest))
        return dest

    def list(self, prefix: str) -> list[dict]:
        out = []
        pag = self.s3.get_paginator("list_objects_v2")
        for page in pag.paginate(Bucket=self.bucket, Prefix=self._k(prefix)):
            for o in page.get("Contents", []):
                k = o["Key"][len(self.prefix):]
                if not k.endswith("/.keep"):
                    out.append({"key": k, "size": o["Size"], "modified": o["LastModified"].timestamp()})
        return out

    def delete(self, key: str):
        super().delete(key)
        self.s3.delete_object(Bucket=self.bucket, Key=self._k(key))

    def delete_prefix(self, prefix: str):
        super().delete_prefix(prefix)
        for o in self.list(prefix):
            self.s3.delete_object(Bucket=self.bucket, Key=self._k(o["key"]))

    def sync_down(self, prefix: str) -> int:
        n = 0
        for o in self.list(prefix):
            self.ensure_local(o["key"])
            n += 1
        return n

    def sync_up(self, local_dir: Path) -> int:
        n = 0
        for p in Path(local_dir).rglob("*"):
            if p.is_file():
                self.s3.upload_file(str(p), self.bucket, self._k(key_of(p)))
                n += 1
        return n

    def describe(self) -> dict:
        return {"backend": "s3", "location": f"s3://{self.bucket}/{self.prefix}",
                "endpoint": self.endpoint or "AWS default", "local_working_copy": str(self.root)}


@lru_cache(maxsize=1)
def get_storage():
    cfg = get_server_settings()
    if cfg.storage_backend == "s3":
        if not cfg.s3_bucket:
            raise RuntimeError("storage backend 's3' needs a bucket (configs/server.json or AIVD_S3_BUCKET)")
        return S3Storage(cfg.s3_bucket, cfg.s3_prefix, cfg.s3_region, cfg.s3_endpoint)
    return LocalStorage()
