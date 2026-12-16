"""
Check a REAL MongoDB with the app's own database layer and measure how fast it is.

    python scripts/verify_mongodb.py                                   # mongodb://localhost:27017
    python scripts/verify_mongodb.py --url mongodb://user:pass@host:27017 --rows 100000

It uses its own temporary database (aivd_verify_<number>) and removes it at the end. It never touches the app's data.
Exit code 0 = every check passed. The same numbers for TinyDB are printed with --compare.
"""
import argparse
import os
import sys
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("AIVD_OFFLINE_TEST", "1")


def timed(label, fn, limit_s=None):
    t = time.perf_counter()
    out = fn()
    dt = time.perf_counter() - t
    ok = limit_s is None or dt <= limit_s
    print(f"  {'[ok]  ' if ok else '[SLOW]'} {label:<44}{dt * 1000:9.1f} ms" + (f"   (limit {limit_s * 1000:.0f} ms)" if limit_s else ""))
    return out, ok


def run(store, rows, name):
    print(f"\n{name}: {rows} job records")
    good = True
    now = time.strftime("%Y-%m-%d %H:%M:%S")

    def fill():
        for i in range(rows):
            store.insert("jobs", {"id": f"v{i:07d}", "kind": "training" if i % 3 else "prediction", "status": "succeeded" if i % 7 else "running",
                                  "params": {"n": i}, "user": "verify", "created": now, "progress": 1.0})
    _, ok = timed(f"insert {rows} records", fill)
    got, ok = timed("find newest 50", lambda: store.find("jobs", sort="created", limit=50), 0.5)
    good &= ok and len(got) == 50
    n, ok = timed("count running jobs", lambda: store.count("jobs", {"status": "running"}), 0.5)
    good &= ok and n > 0
    one, ok = timed("get one record by id", lambda: store.get("jobs", f"v{rows // 2:07d}"), 0.05)
    good &= ok and one is not None
    _, ok = timed("update one record", lambda: store.update("jobs", f"v{rows // 2:07d}", {"status": "failed"}), 0.05)
    good &= ok
    check = store.get("jobs", f"v{rows // 2:07d}")
    good &= bool(check and check["status"] == "failed")
    deleted, ok = timed("delete one record", lambda: store.delete("jobs", f"v{rows // 2:07d}"), 0.05)
    good &= ok and bool(deleted)
    return good


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default=os.environ.get("AIVD_MONGODB_URL", "mongodb://localhost:27017"))
    ap.add_argument("--rows", type=int, default=20000)
    ap.add_argument("--compare", action="store_true", help="also run the same checks on TinyDB")
    a = ap.parse_args()
    from server.db import MongoStore, TinyDBStore
    dbname = f"aivd_verify_{uuid.uuid4().hex[:8]}"
    try:
        if a.url.startswith("mongomock://"):                       # only to test this script itself
            import mongomock
            store = MongoStore(None, dbname, client=mongomock.MongoClient())
        else:
            store = MongoStore(a.url, dbname)
        store.db.client.admin.command("ping")
    except Exception as e:  # noqa: BLE001
        print(f"[FAIL] Could not reach MongoDB at {a.url.split('@')[-1]}: {type(e).__name__}: {e}")
        print("       Is MongoDB running? Docker:  docker compose up -d mongodb      Windows service: net start MongoDB")
        return 2
    try:
        info = store.db.client.server_info()
        print(f"[ok] Connected to MongoDB {info.get('version')} at {a.url.split('@')[-1]}")
        good = run(store, a.rows, "MongoDB")
        if a.compare:
            import tempfile
            run(TinyDBStore(Path(tempfile.mkdtemp()) / "t.json"), min(a.rows, 20000), "TinyDB (for comparison, not part of the result)")
    finally:
        try:
            store.db.client.drop_database(dbname)
            print(f"\n[ok] Temporary database {dbname} removed")
        except Exception:  # noqa: BLE001
            print(f"[warn] Please drop the temporary database {dbname} yourself")
    print("\nRESULT:", "PASS" if good else "FAIL (some steps were slower than expected: see docs/VERIFICATION.md, section MongoDB)")
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(main())
