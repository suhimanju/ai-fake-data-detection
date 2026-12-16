"""
Make a big synthetic image dataset, add it to a RUNNING app, and time the pages that used to be slow.
Optionally train on it, to see how long a large training takes on this computer.

    # 1. start the app (scripts/start_app.ps1 or Docker), 2. then, in the project folder:
    python scripts/benchmark_large_dataset.py --files 100000
    python scripts/benchmark_large_dataset.py --files 20000 --train --model none        # also trains (forensic measurements only)
    python scripts/benchmark_large_dataset.py --files 5000 --train --model clip-vit-base-patch32   # with the downloaded CLIP model

The password is read from the environment variable AIVD_VERIFY_PASSWORD (or typed in). The pictures are tiny
synthetic images ("real" = smooth noise, "AI" = sharper pattern), so the scores mean nothing: only the speed does.
Everything is created in a dataset called  bench-<files>  and deleted at the end unless you pass --keep.
"""
import argparse
import getpass
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

import httpx


def make_files(folder: Path, n: int):
    import cv2
    import numpy as np
    rng = np.random.default_rng(1)
    per = n // 2
    t = time.time()
    for cls in ("real", "fake"):
        d = folder / cls
        d.mkdir(parents=True, exist_ok=True)
        for i in range(per):
            base = rng.integers(0, 255, (8, 8, 3), dtype=np.uint8)
            img = cv2.resize(base, (64, 64), interpolation=cv2.INTER_CUBIC if cls == "real" else cv2.INTER_NEAREST)
            img = np.clip(img.astype(int) + rng.integers(-6, 7, img.shape), 0, 255).astype("uint8")
            cv2.imwrite(str(d / f"{cls}_{i:06d}.jpg"), img, [cv2.IMWRITE_JPEG_QUALITY, 80])
            if i and i % 10000 == 0:
                print(f"  made {i * 2 if cls == 'fake' else i} files…", flush=True)
    print(f"[ok] {per * 2} synthetic images made in {time.time() - t:.0f} s")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://localhost:8000")
    ap.add_argument("--user", default="admin")
    ap.add_argument("--files", type=int, default=20000)
    ap.add_argument("--train", action="store_true")
    ap.add_argument("--model", default="none", help="pretrained model id, or none")
    ap.add_argument("--keep", action="store_true", help="do not delete the dataset at the end")
    a = ap.parse_args()
    pw = os.environ.get("AIVD_VERIFY_PASSWORD") or getpass.getpass(f"Password for {a.user}: ")
    c = httpx.Client(base_url=a.url.rstrip("/") + "/api/v1", timeout=600)
    r = c.post("/auth/login", json={"username": a.user, "password": pw})
    if r.status_code != 200:
        print("[FAIL] Could not sign in:", r.text[:200]); return 2
    h = {"Authorization": "Bearer " + r.json()["access_token"]}
    c.headers.update(h)
    results = []

    def page(label, path, limit):
        t = time.perf_counter(); rr = c.get(path); dt = time.perf_counter() - t
        ok = rr.status_code == 200 and dt <= limit
        results.append(ok)
        print(f"  {'[ok]  ' if ok else '[SLOW]'} {label:<30}{dt:7.2f} s   (limit {limit:g} s, HTTP {rr.status_code})")

    tmp = Path(tempfile.mkdtemp(prefix="aivd_bench_"))
    ds_id = None
    try:
        print(f"STEP 1/4  Making {a.files} synthetic images in {tmp}")
        make_files(tmp / "data", a.files)
        print("STEP 2/4  Importing them into the app (a path import, like the Import button)")
        d = c.post("/datasets", json={"name": f"bench-{a.files}", "data_type": "image", "purpose": "train"}).json()
        ds_id = d["id"]
        t = time.time()
        j = c.post(f"/datasets/{ds_id}/import", json={"path": str(tmp / "data"), "all_files": True}).json()
        while True:
            j = c.get(f"/jobs/{j['id']}").json()
            if j["status"] in ("succeeded", "failed", "cancelled"):
                break
            print(f"  {j['status']}: {j.get('step', '')}  {int((j.get('progress') or 0) * 100)}%", end="\r", flush=True)
            time.sleep(3)
        print(f"\n[{'ok' if j['status'] == 'succeeded' else 'FAIL'}] import {j['status']} in {time.time() - t:.0f} s")
        if j["status"] != "succeeded":
            print(c.get(f"/jobs/{j['id']}/log").json()["text"][-1500:]); return 1
        print("STEP 3/4  Page speed with this dataset present (run twice: the second call is the usual one)")
        for _ in range(2):
            page("Datasets list", "/datasets", 2)
            page("One dataset", f"/datasets/{ds_id}", 2)
            page("Assets and cleanup", "/assets", 5)
            page("Jobs list", "/jobs", 2)
            page("Home summary", "/datasets?purpose=train", 2)
        if a.train:
            print("STEP 4/4  Training (this is the long part: watch the job in the app's Jobs page)")
            body = {"data_type": "image", "datasets": [ds_id], "pretrained_model": a.model, "model_source": "auto", "if_model_fails": "continue"}
            pf = c.post("/training/preflight", json=body).json()
            for chk in pf.get("checks", []):
                print(f"  [{chk['level']}] {chk['title']}")
            t = time.time()
            j = c.post("/training", json=body).json()
            while True:
                j = c.get(f"/jobs/{j['id']}").json()
                if j["status"] in ("succeeded", "failed", "cancelled"):
                    break
                print(f"  {j.get('step', '')}  {int((j.get('progress') or 0) * 100)}%       ", end="\r", flush=True)
                time.sleep(10)
            mins = (time.time() - t) / 60
            print(f"\n[{'ok' if j['status'] == 'succeeded' else 'FAIL'}] training {j['status']} in {mins:.1f} min for {a.files} files")
            results.append(j["status"] == "succeeded")
        else:
            print("STEP 4/4  Training skipped (add --train to measure it)")
    finally:
        if ds_id and not a.keep:
            c.delete(f"/datasets/{ds_id}")
            print("[ok] The benchmark dataset was deleted from the app")
        shutil.rmtree(tmp, ignore_errors=True)
    print("\nRESULT:", "PASS" if all(results) else "FAIL (see the lines marked SLOW or FAIL; docs/VERIFICATION.md, section Large datasets)")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
