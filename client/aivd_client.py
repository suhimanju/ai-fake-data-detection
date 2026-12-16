#!/usr/bin/env python3
"""
Command-line client for the AI Fake Data Detection API (Python standard library only - it runs
on any computer with Python 3.9+, no installation needed).

    python client/aivd_client.py --help
    python client/aivd_client.py login --user admin                      # asks for the password
    python client/aivd_client.py train-from "D:/hackathon/training_zips" --dataset hackathon-train --data-type video --wait
    python client/aivd_client.py test-from  "D:/hackathon/test.zip" --project "Hackathon test" --formats pdf,xlsx,csv
    python client/aivd_client.py analyse my_clip.mp4

The server address comes from --server, or the AIVD_SERVER environment variable
(default http://localhost:8000). The login token is kept in ~/.aivd_token (readable by you only).
"""
from __future__ import annotations

import argparse
import getpass
import json
import mimetypes
import os
import sys
import time
import uuid
from pathlib import Path
from urllib import error, parse, request

TOKEN_FILE = Path.home() / ".aivd_token"
MEDIA = {".mp4", ".mov", ".avi", ".mkv", ".webm", ".m4v", ".mpg", ".mpeg", ".3gp", ".jpg", ".jpeg", ".png", ".webp",
         ".bmp", ".tif", ".tiff", ".wav", ".flac", ".ogg", ".mp3", ".txt", ".md", ".zip", ".csv"}


class Client:
    def __init__(self, server: str, token: str | None = None):
        self.base = server.rstrip("/") + "/api/v1"
        self.token = token

    def call(self, method: str, path: str, body=None, raw: bytes | None = None, headers=None, form=None):
        h = dict(headers or {})
        data = None
        if self.token:
            h["Authorization"] = f"Bearer {self.token}"
        if body is not None:
            data = json.dumps(body).encode()
            h["Content-Type"] = "application/json"
        elif raw is not None:
            data = raw
            h.setdefault("Content-Type", "application/octet-stream")
        elif form is not None:
            data, ctype = _multipart(form)
            h["Content-Type"] = ctype
        req = request.Request(self.base + path, data=data, method=method, headers=h)
        try:
            with request.urlopen(req, timeout=600) as r:
                payload = r.read()
                if "json" in r.headers.get("Content-Type", ""):
                    return json.loads(payload or b"null")
                return payload
        except error.HTTPError as e:
            try:
                detail = json.loads(e.read()).get("detail")
            except Exception:  # noqa: BLE001
                detail = e.reason
            raise SystemExit(f"[error] {method} {path}: HTTP {e.code}: {detail}") from None
        except error.URLError as e:
            raise SystemExit(f"[error] cannot reach {self.base} ({e.reason}). Is the server running?") from None

    get = lambda self, p: self.call("GET", p)  # noqa: E731
    post = lambda self, p, b=None: self.call("POST", p, body=b if b is not None else {})  # noqa: E731
    put = lambda self, p, b=None: self.call("PUT", p, body=b if b is not None else {})  # noqa: E731

    # ---- resumable chunked upload (any size up to the server's limit)
    def upload(self, file: Path, target: dict, relative_path: str | None = None, sort_now=True):
        size = file.stat().st_size
        up = self.post("/uploads", {"filename": file.name, "size": size, "relative_path": relative_path, **target})
        cs, n = up["chunk_size"], up["total_chunks"]
        t0 = time.time()
        with open(file, "rb") as fh:
            for i in range(n):
                fh.seek(i * cs)
                chunk = fh.read(cs)
                for attempt in range(4):
                    try:
                        self.call("PUT", f"/uploads/{up['id']}/chunks/{i}", raw=chunk)
                        break
                    except SystemExit:
                        if attempt == 3:
                            raise
                        time.sleep(2 * (attempt + 1))
                done = (i + 1) / n
                speed = (i + 1) * cs / max(time.time() - t0, 0.01) / 1e6
                print(f"\r  {file.name[:40]:40s} {100 * done:5.1f}%  {speed:6.1f} MB/s", end="", flush=True)
        print()
        return self.post(f"/uploads/{up['id']}/complete?sort_now={'true' if sort_now else 'false'}")

    def upload_path(self, path: Path, target: dict):
        """A file, or every ZIP / media file of a folder (keeping the sub-folder names, which carry the labels)."""
        if path.is_file():
            return [self.upload(path, target)]
        files = [f for f in sorted(path.rglob("*")) if f.is_file() and f.suffix.lower() in MEDIA
                 and not any(p.startswith(".") or p.lower() == "__macosx" for p in f.relative_to(path).parts)]
        if not files:
            raise SystemExit(f"[error] no ZIP or media files in {path}")
        out = []
        for k, f in enumerate(files):
            rel = f.parent.relative_to(path.parent).as_posix()
            out.append(self.upload(f, target, rel, sort_now=k == len(files) - 1))
        return out

    def wait(self, job_id: str, show_log=True):
        offset, last = 0, None
        while True:
            j = self.get(f"/jobs/{job_id}")
            if show_log:
                lg = self.get(f"/jobs/{job_id}/log?offset={offset}")
                offset = lg["offset"]
                if lg["text"]:
                    print(lg["text"], end="", flush=True)
            elif j.get("step") != last:
                last = j.get("step")
                print(f"  {j['status']:9s} {100 * (j.get('progress') or 0):5.1f}%  {last or ''}")
            if j["status"] in ("succeeded", "failed", "cancelled"):
                print(f"\n[{j['status']}] job {job_id}" + (f": {j.get('error')}" if j.get("error") else ""))
                return j
            time.sleep(2)

    def save(self, path: str, out: Path):
        data = self.call("GET", path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(data if isinstance(data, bytes) else json.dumps(data, indent=2).encode())
        print(f"[ok] saved {out} ({out.stat().st_size / 1e3:.0f} kB)")


def _multipart(fields: dict):
    boundary = uuid.uuid4().hex
    parts = []
    for name, value in fields.items():
        if isinstance(value, Path):
            ctype = mimetypes.guess_type(value.name)[0] or "application/octet-stream"
            parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"; filename="{value.name}"\r\n'
                         f"Content-Type: {ctype}\r\n\r\n".encode() + value.read_bytes() + b"\r\n")
        else:
            parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())
    return b"".join(parts) + f"--{boundary}--\r\n".encode(), f"multipart/form-data; boundary={boundary}"


def out(x):
    print(json.dumps(x, indent=2, ensure_ascii=False) if not isinstance(x, (bytes, str)) else x)


def norm_path(text: str) -> Path:
    return Path(os.path.expandvars(os.path.expanduser(text.strip().strip('"').strip("'"))))


def report_files(c: Client, report_id: str, folder: Path):
    for _ in range(300):
        r = c.get(f"/reports/{report_id}")
        if r["status"] != "generating":
            break
        time.sleep(2)
    if r["status"] != "ready":
        raise SystemExit(f"[error] the report export failed: {r.get('error')}")
    for f in r["files"]:
        c.save(f"/reports/{report_id}/files/{f['name']}", folder / f["name"])


def main():
    ap = argparse.ArgumentParser(description="AI Fake Data Detection API client")
    ap.add_argument("--server", default=os.environ.get("AIVD_SERVER", "http://localhost:8000"))
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("login"); a.add_argument("--user", required=True); a.add_argument("--password")
    sub.add_parser("logout"); sub.add_parser("whoami"); sub.add_parser("health"); sub.add_parser("data-types")
    a = sub.add_parser("register"); a.add_argument("--user", required=True); a.add_argument("--name", default="")
    a = sub.add_parser("datasets", help="list datasets, or show one"); a.add_argument("task", nargs="?", help="dataset id")
    a = sub.add_parser("dataset-create", help="create a dataset"); a.add_argument("name"); a.add_argument("--type", default="auto")
    a = sub.add_parser("inspect", help="look at a ZIP/folder/file on the SERVER computer"); a.add_argument("path")
    a.add_argument("--unlabelled", action="store_true")
    a = sub.add_parser("upload", help="upload a file or folder from THIS computer")
    a.add_argument("path"); g = a.add_mutually_exclusive_group(required=True)
    g.add_argument("--task", metavar="DATASET"); g.add_argument("--project")
    a = sub.add_parser("import-path", help="copy a path on the SERVER computer into a dataset or project")
    a.add_argument("path"); g = a.add_mutually_exclusive_group(required=True)
    g.add_argument("--task", metavar="DATASET"); g.add_argument("--project"); a.add_argument("--wait", action="store_true")
    a = sub.add_parser("sort"); a.add_argument("task", metavar="DATASET")
    a = sub.add_parser("models"); a.add_argument("--data-type")
    a = sub.add_parser("model-download"); a.add_argument("model_id"); a.add_argument("--wait", action="store_true")
    a = sub.add_parser("train"); a.add_argument("--data-type", default="video"); a.add_argument("--dataset", required=True,
                                                                                              help="dataset id(s), comma separated")
    a.add_argument("--max-per-class", type=int, default=None, help="partial set: use at most N files per class")
    a.add_argument("--if-model-fails", default="continue", choices=["stop", "continue"])
    a.add_argument("--model", default=None, help="pretrained model id, or none"); a.add_argument("--source", default="auto",
                                                                                                choices=["auto", "local", "online"])
    a.add_argument("--robustness", action="store_true"); a.add_argument("--wait", action="store_true")
    a = sub.add_parser("results"); a.add_argument("--data-type", default="video")
    a = sub.add_parser("analyse"); a.add_argument("file"); a.add_argument("--type", default="auto"); a.add_argument("--no-heatmap", action="store_true")
    a = sub.add_parser("projects"); a.add_argument("--q")
    a = sub.add_parser("project-create"); a.add_argument("name"); a.add_argument("--type", default="auto"); a.add_argument("--tags", default="")
    a = sub.add_parser("predict"); a.add_argument("--source", default="datasets", choices=["datasets", "project", "folder"])
    a.add_argument("--datasets", default="", help="dataset ids, comma separated (source datasets)")
    a.add_argument("--project"); a.add_argument("--folder"); a.add_argument("--formats", default="pdf,docx,xlsx,csv")
    a.add_argument("--wait", action="store_true"); a.add_argument("--out", default="downloads")
    a = sub.add_parser("runs"); a.add_argument("--project")
    a = sub.add_parser("reports"); a.add_argument("--date"); a.add_argument("--project"); a.add_argument("--format"); a.add_argument("--q")
    a = sub.add_parser("download-report"); a.add_argument("report_id"); a.add_argument("--out", default="downloads")
    a = sub.add_parser("download-csv"); a.add_argument("run_id"); a.add_argument("--out", default="predictions.csv")
    a = sub.add_parser("model-access", help="show how the app signs in to Hugging Face (tokens are masked)")
    a = sub.add_parser("model-token", help="save a Hugging Face token in the app (not echoed)"); a.add_argument("--scope", default="default", help="default, video, image, audio, text")
    a = sub.add_parser("model-test", help="test the sign-in, and optionally one model"); a.add_argument("--model", default=None)
    a = sub.add_parser("preflight", help="check a training setup"); a.add_argument("--data-type", default="video"); a.add_argument("--dataset", required=True)
    a.add_argument("--model", default=None); a.add_argument("--source", default="auto"); a.add_argument("--max-per-class", type=int, default=None)
    a = sub.add_parser("jobs"); a = sub.add_parser("job"); a.add_argument("job_id"); a.add_argument("--follow", action="store_true")
    a = sub.add_parser("cancel"); a.add_argument("job_id")
    a = sub.add_parser("train-from", help="ONE STEP: give labelled data (upload or server path), sort it and train")
    a.add_argument("path"); a.add_argument("--data-type", default="video"); a.add_argument("--dataset", required=True, help="dataset id (made if new)")
    a.add_argument("--model", default=None); a.add_argument("--source", default="auto"); a.add_argument("--server-path", action="store_true",
                                                                                                       help="the path is on the server computer (no upload)")
    a.add_argument("--wait", action="store_true")
    a = sub.add_parser("test-from", help="ONE STEP: give new data (upload or server path), predict it and download the reports")
    a.add_argument("path"); a.add_argument("--project", default=None, help="project name (created if new)")
    a.add_argument("--formats", default="pdf,docx,xlsx,csv"); a.add_argument("--server-path", action="store_true")
    a.add_argument("--out", default="downloads")
    args = ap.parse_args()

    token = os.environ.get("AIVD_TOKEN") or (TOKEN_FILE.read_text().strip() if TOKEN_FILE.exists() else None)
    c = Client(args.server, token)
    fm = lambda s: [x.strip() for x in s.split(",") if x.strip()]  # noqa: E731

    if args.cmd in ("login", "register"):
        pw = args.password if args.cmd == "login" and args.password else getpass.getpass("Password: ")
        c.token = None
        r = c.post("/auth/login", {"username": args.user, "password": pw}) if args.cmd == "login" else \
            c.post("/auth/register", {"username": args.user, "password": pw, "full_name": args.name})
        TOKEN_FILE.write_text(r["access_token"])
        try:
            TOKEN_FILE.chmod(0o600)
        except OSError:
            pass
        print(f"[ok] logged in as {r['user']['username']} ({r['user']['role']}); token saved in {TOKEN_FILE}")
    elif args.cmd == "logout":
        TOKEN_FILE.unlink(missing_ok=True); print("[ok] logged out")
    elif args.cmd == "whoami":
        out(c.get("/auth/me"))
    elif args.cmd == "health":
        out(c.get("/health"))
    elif args.cmd == "data-types":
        out(c.get("/data-types"))
    elif args.cmd == "datasets":
        out(c.get(f"/datasets/{args.task}" if args.task else "/datasets"))
    elif args.cmd == "dataset-create":
        out(c.post("/datasets", {"name": args.name, "data_type": args.type}))
    elif args.cmd == "model-access":
        out(c.get("/models/access"))
    elif args.cmd == "model-token":
        tok = getpass.getpass("Hugging Face token (hidden): ").strip()
        out(c.put("/models/access", {"tokens": {args.scope: tok}}) and "saved")
    elif args.cmd == "model-test":
        out(c.post("/models/access/test", {"model_id": args.model}))
    elif args.cmd == "preflight":
        out(c.post("/training/preflight", {"data_type": args.data_type, "datasets": args.dataset.split(","),
                                           "pretrained_model": args.model, "model_source": args.source,
                                           "max_per_class": args.max_per_class}))
    elif args.cmd == "inspect":
        out(c.post("/datasets/inspect", {"path": args.path, "labelled": not args.unlabelled}))
    elif args.cmd == "upload":
        tgt = {"target": "dataset", "task": args.task} if args.task else {"target": "project", "project_id": args.project}
        res = c.upload_path(norm_path(args.path), tgt)
        print(f"[ok] {len(res)} file(s) uploaded")
        if args.task:
            out(res[-1]["result"].get("sort", {}).get("counts"))
    elif args.cmd == "import-path":
        j = c.post(f"/datasets/{args.task}/import", {"path": args.path}) if args.task else \
            c.post(f"/projects/{args.project}/import", {"source": "path", "path": args.path})
        print(f"job {j['id']} started"); args.wait and c.wait(j["id"])
    elif args.cmd == "sort":
        out(c.post(f"/datasets/{args.task}/sort"))
    elif args.cmd == "models":
        for m in c.get("/models" + (f"?data_type={args.data_type}" if args.data_type else ""))["models"]:
            print(f"{m['id']:26s} {'local copy' if m['downloaded'] else 'online':10s} {', '.join(m['data_types']):12s} {m['label']}")
    elif args.cmd == "model-download":
        j = c.post(f"/models/{args.model_id}/download"); print(f"job {j['id']} started"); args.wait and c.wait(j["id"])
    elif args.cmd == "train":
        j = c.post("/training", {"data_type": args.data_type, "datasets": args.dataset.split(","), "pretrained_model": args.model,
                                 "model_source": args.source, "robustness_check": args.robustness,
                                 "max_per_class": args.max_per_class, "if_model_fails": args.if_model_fails})
        print(f"training job {j['id']} started"); args.wait and c.wait(j["id"])
    elif args.cmd == "results":
        d = c.get(f"/detectors/{args.data_type}")
        out(d["summary"]); print(d.get("results_summary_md") or "")
    elif args.cmd == "analyse":
        r = c.call("POST", "/analyses", form={"file": norm_path(args.file), "data_type": args.type,
                                              "heatmap": "false" if args.no_heatmap else "true"})
        print(f"{r['filename']}: {r['verdict']}  (p_fake {r['p_fake']:.3f})")
        for e in r["evidence"]:
            print("  - " + e)
    elif args.cmd == "projects":
        for p in c.get("/projects" + (f"?q={parse.quote(args.q)}" if args.q else "")):
            print(f"{p['id']:34s} {p['n_files']:4d} files  {p['n_runs']:3d} runs  {p['name']}")
    elif args.cmd == "project-create":
        out(c.post("/projects", {"name": args.name, "data_type": args.type, "tags": fm(args.tags)}))
    elif args.cmd == "predict":
        j = c.post("/predictions", {"source": args.source, "project_id": args.project, "folder": args.folder,
                                    "datasets": [d for d in args.datasets.split(",") if d],
                                    "report_formats": fm(args.formats)})
        print(f"prediction job {j['id']} started")
        if args.wait:
            done = c.wait(j["id"], show_log=False)
            if done["status"] == "succeeded":
                c.save(f"/predictions/{j['id']}/files/predictions.csv", Path(args.out) / "predictions.csv")
                rid = c.get(f"/jobs/{j['id']}")["result"].get("report_id")
                if rid:
                    report_files(c, rid, Path(args.out) / rid)
    elif args.cmd == "runs":
        for r in c.get("/predictions" + (f"?project_id={args.project}" if args.project else "")):
            print(f"{r['run_id']:26s} {r['status']:10s} {r['n_files'] or '-':>5} files  {r['source']}  report {r['report_id'] or '-'}")
    elif args.cmd == "reports":
        q = {k: v for k, v in {"date_from": args.date, "date_to": args.date, "project_id": args.project,
                               "format": args.format, "q": args.q}.items() if v}
        for r in c.get("/reports?" + parse.urlencode(q)):
            print(f"{r['id']:32s} {r['date']}  {r['status']:10s} {','.join(r['formats']):24s} {r['title']}")
    elif args.cmd == "download-report":
        report_files(c, args.report_id, Path(args.out) / args.report_id)
    elif args.cmd == "download-csv":
        c.save(f"/predictions/{args.run_id}/files/predictions.csv", Path(args.out))
    elif args.cmd == "jobs":
        for j in c.get("/jobs"):
            print(f"{j['id']:26s} {j['kind']:15s} {j['status']:10s} {100 * (j.get('progress') or 0):5.1f}%  {j['created']}")
    elif args.cmd == "job":
        c.wait(args.job_id) if args.follow else out(c.get(f"/jobs/{args.job_id}"))
    elif args.cmd == "cancel":
        out(c.post(f"/jobs/{args.job_id}/cancel"))
    elif args.cmd == "train-from":
        if not any(d["id"] == args.dataset for d in c.get("/datasets")):
            c.post("/datasets", {"name": args.dataset, "data_type": args.data_type, "id": args.dataset})
        if args.server_path:
            j = c.post(f"/datasets/{args.dataset}/import", {"path": args.path})
            if c.wait(j["id"], show_log=False)["status"] != "succeeded":
                raise SystemExit(1)
        else:
            c.upload_path(norm_path(args.path), {"target": "dataset", "task": args.dataset})
        print("sorted:", json.dumps(c.get(f"/datasets/{args.dataset}")["counts"]))
        j = c.post("/training", {"data_type": args.data_type, "datasets": [args.dataset], "pretrained_model": args.model,
                                 "model_source": args.source})
        print(f"training job {j['id']} started")
        if args.wait and c.wait(j["id"])["status"] == "succeeded":
            out(c.get(f"/detectors/{args.data_type}")["summary"])
    elif args.cmd == "test-from":
        name = args.project or f"Test {time.strftime('%Y-%m-%d %H:%M')}"
        found = [p for p in c.get("/projects?q=" + parse.quote(name)) if p["name"] == name]
        pid = found[0]["id"] if found else c.post("/projects", {"name": name, "tags": ["test"]})["id"]
        print(f"project {name} ({pid})")
        if args.server_path:
            j = c.post(f"/projects/{pid}/import", {"source": "path", "path": args.path})
            if c.wait(j["id"], show_log=False)["status"] != "succeeded":
                raise SystemExit(1)
        else:
            c.upload_path(norm_path(args.path), {"target": "project", "project_id": pid})
        j = c.post(f"/projects/{pid}/runs", {"report_formats": fm(args.formats)})
        print(f"prediction job {j['id']} started")
        done = c.wait(j["id"], show_log=False)
        if done["status"] != "succeeded":
            raise SystemExit(1)
        folder = Path(args.out) / time.strftime("%Y-%m-%d") / pid
        c.save(f"/predictions/{j['id']}/files/predictions.csv", folder / "predictions.csv")
        rid = c.get(f"/jobs/{j['id']}")["result"].get("report_id")
        if rid:
            report_files(c, rid, folder)
        print(f"[ok] everything is in {folder}")


if __name__ == "__main__":
    sys.exit(main())
