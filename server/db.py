"""
NoSQL document database for the server.

Collections (each record is a JSON document with a unique "id"):
  users      - accounts (password hashes only)
  projects   - prediction projects (name, description, data type, tags, files)
  jobs       - background jobs (training, predictions, model downloads, report exports)
  analyses   - single-file analysis results
  runs       - batch prediction runs (predictions.csv per run)
  reports    - exported reports (formats, date folder, project)
  uploads    - chunked (resumable) uploads in progress

Two interchangeable back-ends, chosen in configs/server.json -> "database":
  tinydb   - one JSON file on this computer (default; nothing to install or run)
  mongodb  - a MongoDB server (for real deployments, several users, backups)
Both offer the same small interface: insert, get, update, delete, find, search, count.
"""
from __future__ import annotations

import copy
import re
import threading
from functools import lru_cache

from .config import get_server_settings

COLLECTIONS = ("users", "projects", "jobs", "analyses", "runs", "reports", "uploads", "datasets", "sessions", "audit", "oidc_codes")
# fields searched or sorted on a lot: indexed in MongoDB so lists stay fast with millions of records
INDEXES = {"sessions": ["username", "expires"], "audit": ["ts", "user", "action"], "jobs": ["status", "created", "user"],
           "runs": ["created"], "reports": ["created"], "uploads": ["status"], "oidc_codes": ["expires"]}


def _match(doc: dict, flt: dict) -> bool:
    for k, v in (flt or {}).items():
        cur = doc
        for part in k.split("."):
            cur = cur.get(part) if isinstance(cur, dict) else None
        if isinstance(v, dict) and any(op.startswith("$") for op in v):
            for op, arg in v.items():
                if op == "$in" and cur not in arg:
                    return False
                if op == "$ne" and cur == arg:
                    return False
                if op == "$gte" and (cur is None or cur < arg):
                    return False
                if op == "$lt" and (cur is None or cur >= arg):
                    return False
                if op == "$gt" and (cur is None or cur <= arg):
                    return False
                if op == "$lte" and (cur is None or cur > arg):
                    return False
                if op == "$contains" and (not isinstance(cur, (list, str)) or arg not in cur):
                    return False
        elif cur != v:
            return False
    return True


def _text_hit(doc: dict, text: str, fields) -> bool:
    rx = re.compile(re.escape(text), re.IGNORECASE)
    for f in fields:
        cur = doc
        for part in f.split("."):
            cur = cur.get(part) if isinstance(cur, dict) else None
        vals = cur if isinstance(cur, list) else [cur]
        if any(v is not None and rx.search(str(v)) for v in vals):
            return True
    return False


class TinyDBStore:
    """Embedded document store in one JSON file (thread-safe through a lock)."""

    name = "tinydb"

    def __init__(self, path):
        from tinydb import TinyDB
        from tinydb.middlewares import CachingMiddleware
        from tinydb.storages import JSONStorage
        path.parent.mkdir(parents=True, exist_ok=True)
        # The whole file is kept in memory and written back in the background (every 2 s when something changed,
        # and when the server stops). Without this every request re-read and re-wrote the full file, which made
        # the app slow as sessions and the audit log grew. One server process uses a TinyDB file; many use MongoDB.
        CachingMiddleware.WRITE_CACHE_SIZE = 10 ** 9
        self.db = TinyDB(str(path), storage=CachingMiddleware(JSONStorage), ensure_ascii=False)
        self.lock = threading.RLock()
        self.path = path
        self._dirty = False
        threading.Thread(target=self._flusher, name="db-flush", daemon=True).start()
        import atexit
        atexit.register(self.flush)

    def _flusher(self):
        import time
        while True:
            time.sleep(2)
            if self._dirty:
                self.flush()

    def flush(self):
        with self.lock:
            try:
                self.db.storage.flush()
                self._dirty = False
            except Exception:  # noqa: BLE001  (the file may be gone during shutdown)
                pass

    def _t(self, coll):
        return self.db.table(coll)

    def insert(self, coll: str, doc: dict) -> dict:
        with self.lock:
            from tinydb import Query
            if self._t(coll).contains(Query().id == doc["id"]):
                raise ValueError(f"{coll}: id {doc['id']} already exists")
            self._t(coll).insert(copy.deepcopy(doc))
            self._dirty = True
        return doc

    def get(self, coll: str, doc_id: str) -> dict | None:
        from tinydb import Query
        with self.lock:
            d = self._t(coll).get(Query().id == doc_id)
        return dict(d) if d else None

    def update(self, coll: str, doc_id: str, fields: dict) -> dict | None:
        from tinydb import Query
        with self.lock:
            self._t(coll).update(copy.deepcopy(fields), Query().id == doc_id)
            self._dirty = True
            d = self._t(coll).get(Query().id == doc_id)
        return dict(d) if d else None

    def delete(self, coll: str, doc_id: str) -> bool:
        from tinydb import Query
        with self.lock:
            self._dirty = True
            return bool(self._t(coll).remove(Query().id == doc_id))

    def find(self, coll: str, flt: dict | None = None, sort: str | None = None, desc: bool = True,
             limit: int = 0, text: str | None = None, text_fields=()) -> list[dict]:
        with self.lock:                    # filter, sort and cut first; only the rows that are returned are copied
            docs = [d for d in self._t(coll).all() if _match(d, flt or {}) and (not text or _text_hit(d, text, text_fields))]
            if sort:
                docs.sort(key=lambda d: (d.get(sort) is None, d.get(sort) or ""), reverse=desc)
            return [dict(d) for d in (docs[:limit] if limit else docs)]

    def count(self, coll: str, flt: dict | None = None) -> int:
        with self.lock:
            if not flt:
                return len(self._t(coll))
            return sum(1 for d in self._t(coll).all() if _match(d, flt))


class MongoStore:
    """MongoDB back-end (pymongo). Same interface; text search uses case-insensitive regex."""

    name = "mongodb"

    def __init__(self, url, database, client=None):
        if client is None:
            from pymongo import MongoClient
            client = MongoClient(url, serverSelectionTimeoutMS=5000)
        self.db = client[database]
        for c in COLLECTIONS:
            self.db[c].create_index("id", unique=True)
            for f in INDEXES.get(c, []):
                self.db[c].create_index(f)

    @staticmethod
    def _clean(d):
        if d:
            d.pop("_id", None)
        return d

    @staticmethod
    def _q(flt):
        q = {}
        for k, v in (flt or {}).items():
            if isinstance(v, dict) and "$contains" in v:
                q[k] = v["$contains"]
            else:
                q[k] = v
        return q

    def insert(self, coll, doc):
        self.db[coll].insert_one(copy.deepcopy(doc))
        return doc

    def get(self, coll, doc_id):
        return self._clean(self.db[coll].find_one({"id": doc_id}))

    def update(self, coll, doc_id, fields):
        self.db[coll].update_one({"id": doc_id}, {"$set": copy.deepcopy(fields)})
        return self.get(coll, doc_id)

    def delete(self, coll, doc_id):
        return self.db[coll].delete_one({"id": doc_id}).deleted_count > 0

    def find(self, coll, flt=None, sort=None, desc=True, limit=0, text=None, text_fields=()):
        q = self._q(flt)
        if text and text_fields:
            rx = {"$regex": re.escape(text), "$options": "i"}
            q = {"$and": [q, {"$or": [{f: rx} for f in text_fields]}]} if q else {"$or": [{f: rx} for f in text_fields]}
        cur = self.db[coll].find(q)
        if sort:
            cur = cur.sort(sort, -1 if desc else 1)
        if limit:
            cur = cur.limit(limit)
        return [self._clean(d) for d in cur]

    def count(self, coll, flt=None):
        return self.db[coll].count_documents(self._q(flt))


@lru_cache(maxsize=1)
def get_db():
    cfg = get_server_settings()
    if cfg.db_backend == "mongodb":
        if cfg.mongodb_url.startswith("mongomock://"):          # automated tests only
            import mongomock
            return MongoStore(None, cfg.mongodb_database, client=mongomock.MongoClient())
        return MongoStore(cfg.mongodb_url, cfg.mongodb_database)
    return TinyDBStore(cfg.tinydb_file)


def info() -> dict:
    db = get_db()
    cfg = get_server_settings()
    where = str(cfg.tinydb_file) if db.name == "tinydb" else cfg.mongodb_url.split("@")[-1]
    return {"backend": db.name, "location": where, "counts": {c: db.count(c) for c in COLLECTIONS}}
