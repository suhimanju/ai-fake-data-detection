"""
End-to-end test of the REST API with small generated data (no internet needed).

    set AIVD_OFFLINE_TEST=1   (Windows: $env:AIVD_OFFLINE_TEST=1)
    python -m pytest tests -q

AIVD_OFFLINE_TEST=1 makes the pretrained models use random weights and the model download
write placeholder files, so the whole flow runs offline in a few minutes. The scores mean nothing.
Run it on a COPY of the project: it writes data, models and users.
"""
import io
import os
import time
import zipfile

import numpy as np
import pytest

os.environ.setdefault("AIVD_OFFLINE_TEST", "1")
os.environ.setdefault("AIVD_DATA_DIR", "server_data_test")

from fastapi.testclient import TestClient  # noqa: E402

from server import security  # noqa: E402
from server.app import create_app  # noqa: E402

API = "/api/v1"


def _video_bytes(fake: bool, seed: int) -> bytes:
    import tempfile

    import cv2
    rng = np.random.default_rng(seed)
    path = os.path.join(tempfile.mkdtemp(), "v.mp4")
    vw = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*"mp4v"), 25, (320, 240))
    base = rng.integers(0, 255, (60, 80, 3), dtype=np.uint8)
    for i in range(40):
        f = cv2.resize(np.roll(base, i, axis=1), (320, 240), interpolation=cv2.INTER_CUBIC)
        if fake:
            f = cv2.GaussianBlur(f, (7, 7), 0)
        else:
            f = np.clip(f.astype(np.int16) + rng.normal(0, 12, f.shape), 0, 255).astype(np.uint8)
        vw.write(f)
    vw.release()
    with open(path, "rb") as fh:
        return fh.read()


def _zip(files: dict) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)
    return buf.getvalue()


@pytest.fixture(scope="module")
def client():
    app = create_app()
    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="module")
def admin(client):
    if not security.get_user("admin"):
        security.create_user("admin", "Test-pass-123", "admin")
    r = client.post(f"{API}/auth/login", json={"username": "admin", "password": "Test-pass-123"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def wait(client, h, job_id, timeout=900):
    t0 = time.time()
    while time.time() - t0 < timeout:
        j = client.get(f"{API}/jobs/{job_id}", headers=h).json()
        if j["status"] in ("succeeded", "failed", "cancelled"):
            return j
        time.sleep(1)
    raise TimeoutError(job_id)


def test_health_and_auth(client, admin):
    assert client.get(f"{API}/health").json()["status"] == "ok"
    assert client.get(f"{API}/datasets").status_code == 401
    assert client.post(f"{API}/auth/login", json={"username": "admin", "password": "nope-1234"}).status_code == 401
    me = client.get(f"{API}/auth/me", headers=admin).json()
    assert me["role"] == "admin"
    assert client.get(f"{API}/auth/me", headers={"Authorization": "Bearer x.y.z"}).status_code == 401
    form = client.post(f"{API}/auth/token", data={"username": "admin", "password": "Test-pass-123"})
    assert form.status_code == 200


def test_users_and_roles(client, admin):
    r = client.post(f"{API}/users", headers=admin, json={"username": "ana", "password": "Analyst-123", "role": "analyst", "must_change_password": False})
    assert r.status_code in (201, 400)
    tok = client.post(f"{API}/auth/login", json={"username": "ana", "password": "Analyst-123"}).json()["access_token"]
    ana = {"Authorization": f"Bearer {tok}"}
    assert client.get(f"{API}/users", headers=ana).status_code == 403
    assert client.post(f"{API}/training", headers=ana, json={"data_type": "video"}).status_code == 403
    assert client.get(f"{API}/data-types", headers=ana).status_code == 200
    assert client.patch(f"{API}/users/ana", headers=admin, json={"full_name": "Ana"}).json()["full_name"] == "Ana"
    assert client.delete(f"{API}/users/admin", headers=admin).status_code == 400   # not yourself
    assert client.delete(f"{API}/users/ana", headers=admin).status_code == 200


def test_datasets_upload_and_sort(client, admin):
    for ds_id in ("sample", "test", "train"):                  # datasets must be created first (any id is allowed)
        assert client.post(f"{API}/datasets", headers=admin, json={"name": ds_id, "id": ds_id, "data_type": "video", "purpose": "test" if ds_id == "test" else "train"}).status_code == 201
    assert client.post(f"{API}/datasets/nothing/files", headers=admin, files=[("files", ("a.txt", b"x"))]).status_code == 404
    files = {f"sample/Real/real_{i}.mp4": _video_bytes(False, i) for i in range(3)}
    files |= {f"sample/AI/ai_{i}.mp4": _video_bytes(True, 10 + i) for i in range(3)}
    r = client.post(f"{API}/datasets/sample/files", headers=admin,
                    files=[("files", ("Sample.zip", _zip(files), "application/zip"))])
    assert r.status_code == 201, r.text
    c = r.json()["sort"]["counts"]["video"]
    assert c["real"] == 3 and c["fake"] == 3
    test = {f"clip_{i:04d}.mp4": _video_bytes(i % 2 == 0, 50 + i) for i in range(4)}
    r = client.post(f"{API}/datasets/test/files", headers=admin,
                    files=[("files", ("test.zip", _zip(test), "application/zip"))])
    assert r.status_code == 201
    ds = {d["id"]: d for d in client.get(f"{API}/datasets", headers=admin).json()}
    assert ds["sample"]["counts"]["video"]["real"] == 3 and ds["test"]["sorted"]
    assert client.delete(f"{API}/datasets/sample/files/..%2F..%2Fconfigs%2Fsettings.json", headers=admin).status_code in (400, 404)


def test_models(client, admin):
    r = client.get(f"{API}/models", headers=admin, params={"data_type": "video"}).json()
    assert any(m["id"] == "clip-vit-base-patch32" for m in r["models"])
    j = client.post(f"{API}/models/clip-vit-base-patch32/download", headers=admin).json()
    assert wait(client, admin, j["id"])["status"] == "succeeded"
    assert client.get(f"{API}/models/clip-vit-base-patch32", headers=admin).json()["downloaded"]
    bad = client.post(f"{API}/training", headers=admin, json={"data_type": "video", "pretrained_model": "gpt2"})
    assert bad.status_code == 400


def test_training_and_results(client, admin):
    j = client.post(f"{API}/training", headers=admin, json={"data_type": "video", "datasets": ["sample"],
                                                            "pretrained_model": "clip-vit-base-patch32",
                                                            "model_source": "local"}).json()
    done = wait(client, admin, j["id"])
    log = client.get(f"{API}/jobs/{j['id']}/log", headers=admin).json()["text"]
    assert done["status"] == "succeeded", log[-2000:]
    dets = client.get(f"{API}/detectors", headers=admin).json()
    v = next(d for d in dets if d["data_type"] == "video")
    assert v["trained"] and v["pretrained_model"] == "clip-vit-base-patch32"
    assert client.get(f"{API}/detectors/video", headers=admin).json()["validation"]["n_videos"] == 6
    assert client.get(f"{API}/detectors/video/charts/roc", headers=admin).headers["content-type"] == "image/png"
    assert client.get(f"{API}/detectors/video/dataset-summary", headers=admin).json()["n_files"] == 6
    # v3.6: data audit, calibration, error costs, grouping-threshold sensitivity and explanation scope are recorded
    val = client.get(f"{API}/detectors/video", headers=admin).json()["validation"]
    for key in ("data_audit", "calibration", "cost_policy", "threshold_sensitivity", "explanation_scope"):
        assert key in val, key
    assert val["calibration"]["chosen"] in ("none", "platt", "isotonic")
    assert 0 < val["cost_policy"]["bayes_threshold"] < 1
    assert "SHAP" in val["explanation_scope"]
    assert val["source_groups"].get("fingerprints") is not None
    dash = client.get(f"{API}/detectors/video/dashboard", headers=admin)
    assert dash.status_code == 200, dash.text
    d = dash.json()
    assert len(d["stages"]) == 5 and d["leaderboard"] and d["leaderboard"][-1]["final"]
    assert {"AUC", "F1", "Brier", "checkpoints"} <= set(d["kpis"]) and d["confusion"]
    assert "roc" in d["charts"] and isinstance(d["training_log"], str)
    assert client.get(f"{API}/detectors/audio/dashboard", headers=admin).status_code == 404


def test_analyse_one_file(client, admin):
    r = client.post(f"{API}/analyses", headers=admin, data={"data_type": "auto"},
                    files={"file": ("check_me.mp4", _video_bytes(True, 99), "video/mp4")})
    assert r.status_code == 200, r.text
    res = r.json()
    assert 0 <= res["p_fake"] <= 1 and res["verdict"] and res["evidence"]
    assert res["summary"] and "frame_scores" in res and res["peak_frame"]
    assert res["top_frames"] and client.get(res["top_frames"][0]["url"], headers=admin).headers["content-type"] == "image/png"
    img = client.get(res["image_urls"]["shap"], headers=admin)
    assert img.status_code == 200 and img.headers["content-type"] == "image/png"
    wrong = client.post(f"{API}/analyses", headers=admin, data={"data_type": "audio"},
                        files={"file": ("x.mp4", b"123", "video/mp4")})
    assert wrong.status_code == 400
    assert client.get(f"{API}/analyses", headers=admin).json()[0]["analysis_id"] == res["analysis_id"]


def test_batch_predictions_and_all_report_formats(client, admin, monkeypatch):
    monkeypatch.setenv("AIVD_PREDICT_WORKERS", "3")      # several files are measured at once; the result must be identical
    j = client.post(f"{API}/predictions", headers=admin,
                    json={"source": "datasets", "datasets": ["test"], "report_formats": ["pdf", "docx", "pptx", "xlsx", "csv"]}).json()
    done = wait(client, admin, j["id"])
    assert done["status"] == "succeeded", client.get(f"{API}/jobs/{j['id']}/log", headers=admin).json()["text"][-1500:]
    run = client.get(f"{API}/predictions/{j['id']}", headers=admin).json()
    assert run["report"]["all_checks_passed"] and len(run["rows"]) == 4 and run["n_rows"] == 4 and not run["rows_truncated"]
    # the fast path (batches, several workers) must give the same numbers as scoring one file at a time
    from tools import predict as P
    from aivd.extract import extract_item
    types = sorted({r["type"] for r in run["rows"]})
    eng = P.load_engines(types, verbose=False)
    csv = {r["filename"]: r["p_fake"] for r in run["rows"]}
    from aivd.organize import manifest_files
    by_name = {pp.name: pp for pp in manifest_files("test", None, None)}
    checked = 0
    for r in run["rows"]:
        if r["type"] not in eng or r["p_fake"] is None:
            continue
        det, ext = eng[r["type"]]
        if r["filename"] not in by_name:
            continue
        one = det.predict([{**extract_item(by_name[r["filename"]], ext, modality=r["type"]), "filename": r["filename"]}]).iloc[0]["p_fake"]
        assert abs(float(one) - float(csv[r["filename"]])) < 1e-3, (r["filename"], one, csv[r["filename"]])
        checked += 1
    assert checked >= 1
    ana = client.get(f"{API}/predictions/{j['id']}/analysis", headers=admin)
    assert ana.status_code == 200, ana.text
    a = ana.json()
    assert a["n_files"] == 4 and sum(a["verdicts"].values()) == 4 and sum(b["count"] for b in a["histogram"]) == 4
    assert a["evidence_for"] and "video" in a["models"]
    its = client.get(f"{API}/predictions/{j['id']}/items", headers=admin, params={"sort": "p_fake", "limit": 2}).json()
    assert its["total"] == 4 and len(its["items"]) == 2 and its["items"][0]["p_fake"] >= its["items"][1]["p_fake"]
    assert client.get(f"{API}/predictions/{j['id']}/items", headers=admin, params={"q": "zzzz-none"}).json()["total"] == 0
    assert client.get(f"{API}/predictions/{j['id']}/items", headers=admin, params={"sort": "evil"}).status_code == 422
    ev = client.get(f"{API}/predictions/{j['id']}/evidence", headers=admin, params={"filename": a["evidence_for"][0]})
    assert ev.status_code == 200 and ev.json()["evidence"]["signals"]
    assert client.get(f"{API}/predictions/{j['id']}/evidence", headers=admin, params={"filename": "nope.mp4"}).status_code == 404
    gal = client.get(f"{API}/predictions/{j['id']}/gallery", headers=admin)
    assert gal.status_code == 200 and gal.json()["total"] == len(a["evidence_for"])
    if gal.json()["items"]:
        assert client.get(gal.json()["items"][0]["url"], headers=admin).headers["content-type"] == "image/png"
    csv = client.get(f"{API}/predictions/{j['id']}/files/predictions.csv", headers=admin).text
    assert csv.splitlines()[0] == "filename,p_fake" and len(csv.splitlines()) == 5
    rid = client.get(f"{API}/jobs/{j['id']}", headers=admin).json()["result"]["report_id"]
    exp = wait(client, admin, client.get(f"{API}/reports/{rid}", headers=admin).json()["job_id"])
    assert exp["status"] == "succeeded", client.get(f"{API}/jobs/{exp['id']}/log", headers=admin).json()["text"][-1500:]
    pj = client.get(f"{API}/jobs/{j['id']}", headers=admin).json()
    assert exp["data_type"] == pj["data_type"]                # a report export carries the tag of the run it reports on
    assert (exp["params"].get("datasets") or None) == (pj["params"].get("datasets") or None)
    rep = client.get(f"{API}/reports/{rid}", headers=admin).json()
    assert rep["status"] == "ready"
    names = {f["name"] for f in rep["files"]}
    assert "predictions.csv" not in names                    # one CSV per report; the submission file stays with the run
    by_ext = {n.rsplit(".", 1)[-1]: n for n in names if n.startswith("AI_Fake_Data_Detection_Report_")}
    assert {"pdf", "docx", "pptx", "xlsx", "csv"} <= set(by_ext), names
    pdf = client.get(f"{API}/reports/{rid}/files/{by_ext['pdf']}", headers=admin)
    assert pdf.content[:4] == b"%PDF"
    for ext in ("docx", "pptx", "xlsx"):     # every format is a real Office file with the same full content
        assert client.get(f"{API}/reports/{rid}/files/{by_ext[ext]}", headers=admin).content[:2] == b"PK"
    today = time.strftime("%Y-%m-%d")
    assert client.get(f"{API}/reports/calendar", headers=admin).json()["days"][today] >= 1
    assert client.get(f"{API}/reports", headers=admin, params={"date_from": today, "format": "pptx"}).json()
    assert f"/reports/{today.replace('-', '/')}/" in rep["folder"].replace("\\", "/")
    up = client.post(f"{API}/predictions/upload", headers=admin, params={"report_formats": ["csv"]},
                     files=[("files", ("one.mp4", _video_bytes(False, 7), "video/mp4"))]).json()
    assert wait(client, admin, up["id"])["status"] == "succeeded"
    assert client.get(f"{API}/predictions", headers=admin).json()[0]["run_id"] == up["id"]


def test_projects_chunked_upload_and_run(client, admin):
    p = client.post(f"{API}/projects", headers=admin, json={"name": "Hackathon test subset", "tags": ["hackathon"],
                                                           "data_type": "video"}).json()
    pid = p["id"]
    data = _zip({f"subset/clip_{i:04d}.mp4": _video_bytes(i % 2 == 1, 200 + i) for i in range(3)})
    up = client.post(f"{API}/uploads", headers=admin, json={"filename": "subset.zip", "size": len(data),
                                                            "target": "project", "project_id": pid}).json()
    cs = up["chunk_size"]
    # send the chunks out of order, one twice, to check resume logic
    idx = list(range(up["total_chunks"]))[::-1]
    for i in idx + idx[:1]:
        r = client.put(f"{API}/uploads/{up['id']}/chunks/{i}", headers=admin, content=data[i * cs:(i + 1) * cs])
        assert r.status_code == 200, r.text
    assert client.get(f"{API}/uploads/{up['id']}", headers=admin).json()["n_missing"] == 0
    done = client.post(f"{API}/uploads/{up['id']}/complete", headers=admin).json()
    assert done["status"] == "complete"
    assert client.get(f"{API}/projects/{pid}/files", headers=admin).json()[0]["name"] == "subset.zip"
    assert client.get(f"{API}/projects", headers=admin, params={"q": "hackathon"}).json()[0]["id"] == pid
    j = client.post(f"{API}/projects/{pid}/runs", headers=admin, json={"report_formats": ["xlsx", "csv"]}).json()
    assert wait(client, admin, j["id"])["status"] == "succeeded", \
        client.get(f"{API}/jobs/{j['id']}/log", headers=admin).json()["text"][-1500:]
    run = client.get(f"{API}/predictions/{j['id']}", headers=admin).json()
    assert len(run["rows"]) == 3
    rid = client.get(f"{API}/jobs/{j['id']}", headers=admin).json()["result"]["report_id"]
    wait(client, admin, client.get(f"{API}/reports/{rid}", headers=admin).json()["job_id"])
    proj = client.get(f"{API}/projects/{pid}", headers=admin).json()
    assert proj["runs"][0]["run_id"] == j["id"] and proj["reports"][0]["project_name"] == "Hackathon test subset"
    assert client.get(f"{API}/reports", headers=admin, params={"project_id": pid}).json()
    too_big = client.post(f"{API}/uploads", headers=admin, json={"filename": "x.zip", "size": 25 * 10**9,
                                                                 "target": "project", "project_id": pid})
    assert too_big.status_code == 413


def test_inspect_and_import_from_path(client, admin, tmp_path):
    # an unorganised folder: labels only in a labels.csv and in file names
    (tmp_path / "mixed").mkdir()
    for i in range(2):
        (tmp_path / "mixed" / f"clip{i}.mp4").write_bytes(_video_bytes(False, 300 + i))
        (tmp_path / "mixed" / f"ai_clip{i}.mp4").write_bytes(_video_bytes(True, 310 + i))
    (tmp_path / "mixed" / "labels.csv").write_text("filename,label\nclip0.mp4,real\nclip1.mp4,real\n")
    info = client.post(f"{API}/datasets/inspect", headers=admin, json={"path": str(tmp_path / "mixed")}).json()
    assert info["layout"] == "labelled", info
    assert info["labels"] == {"video:real": 2, "video:fake": 2}
    j = client.post(f"{API}/datasets/train/import", headers=admin, json={"path": f'"{tmp_path / "mixed"}"'}).json()
    assert wait(client, admin, j["id"])["status"] == "succeeded", \
        client.get(f"{API}/jobs/{j['id']}/log", headers=admin).json()["text"][-1500:]
    ds = client.get(f"{API}/datasets/train", headers=admin).json()
    assert (ds["counts"]["video"]["real"], ds["counts"]["video"]["fake"]) == (2, 2)
    bad = client.post(f"{API}/datasets/inspect", headers=admin, json={"path": "/no/such/folder"})
    assert bad.status_code == 400


def test_system_storage(client, admin):
    info = client.get(f"{API}/system/storage", headers=admin).json()
    assert info["database"]["backend"] in ("tinydb", "mongodb") and info["storage"]["backend"] in ("local", "s3")


def test_cancel_job(client, admin):
    j = client.post(f"{API}/training", headers=admin, json={"data_type": "video", "datasets": ["sample"]}).json()
    time.sleep(0.5)
    c = client.post(f"{API}/jobs/{j['id']}/cancel", headers=admin).json()
    assert c["status"] == "cancelled"
    assert wait(client, admin, j["id"])["status"] == "cancelled"


def test_registration_and_providers(client, admin):
    prov = client.get(f"{API}/auth/providers").json()
    assert prov["password"] and prov["registration"] is True
    r = client.post(f"{API}/auth/register", json={"username": "newbie", "password": "Str0ng-Pass-77", "full_name": "N"})
    assert r.status_code == 201 and r.json()["user"]["role"] == "analyst"
    assert client.post(f"{API}/auth/register", json={"username": "newbie", "password": "Str0ng-Pass-77"}).status_code == 400
    assert client.post(f"{API}/auth/register", json={"username": "weak", "password": "12345678"}).status_code == 400


def test_google_sign_in_flow(client, admin, monkeypatch):
    """The whole 'Sign in with Google' round trip with Google's endpoints replaced by fakes."""
    from server.config import get_server_settings
    from server.routers import auth as auth_router
    cfg = get_server_settings()
    cfg.oidc["google"].update(enabled=True, client_id="test-client", admin_emails=[])
    monkeypatch.setenv("AIVD_GOOGLE_CLIENT_SECRET", "test-secret")
    auth_router._discovery[cfg.oidc["google"]["discovery_url"]] = {
        "authorization_endpoint": "https://accounts.example/auth", "token_endpoint": "https://accounts.example/token",
        "userinfo_endpoint": "https://accounts.example/userinfo"}

    class Resp:
        def __init__(self, data):
            self.data = data

        def raise_for_status(self):
            pass

        def json(self):
            return self.data
    monkeypatch.setattr(auth_router.httpx, "post", lambda *a, **k: Resp({"access_token": "abc"}))
    monkeypatch.setattr(auth_router.httpx, "get", lambda *a, **k: Resp({"email": "Student@Example.org",
                                                                          "email_verified": True, "name": "Student"}))
    assert any(p["id"] == "google" and p["configured"] for p in client.get(f"{API}/auth/providers").json()["providers"])
    r = client.get(f"{API}/auth/oidc/google/login", follow_redirects=False)
    assert r.status_code == 302 and r.headers["location"].startswith("https://accounts.example/auth?")
    from urllib.parse import parse_qs, urlparse
    state = parse_qs(urlparse(r.headers["location"]).query)["state"][0]
    cb = client.get(f"{API}/auth/oidc/google/callback", params={"code": "c", "state": state}, follow_redirects=False)
    assert cb.status_code == 302 and cb.headers["location"].startswith("/#code="), cb.headers["location"]
    code = cb.headers["location"].split("code=")[1]
    ex = client.post(f"{API}/auth/exchange", json={"code": code})
    assert ex.status_code == 200
    assert client.post(f"{API}/auth/exchange", json={"code": code}).status_code == 401      # one-time only
    tok = ex.json()["access_token"]
    me = client.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {tok}"}).json()
    assert me["username"] == "student@example.org" and me["provider"] == "google"
    bad = client.get(f"{API}/auth/oidc/google/callback", params={"code": "c", "state": "wrong"}, follow_redirects=False)
    assert "login_error" in bad.headers["location"]
    pw = client.post(f"{API}/auth/login", json={"username": "student@example.org", "password": "whatever1"})
    assert pw.status_code == 401
    cfg.oidc["google"]["enabled"] = False


def test_dataset_library_preflight_and_model_access(client, admin):
    """Any dataset name works (not only train/sample/test); pre-flight explains problems; tokens are never returned."""
    r = client.post(f"{API}/datasets", headers=admin, json={"name": "My Clips", "data_type": "video"})
    assert r.status_code == 201 and r.json()["id"] == "my-clips"
    assert client.post(f"{API}/datasets", headers=admin, json={"name": "x", "id": "Bad Id"}).status_code in (400, 422)
    files = {f"real/r_{i}.mp4": _video_bytes(False, 200 + i) for i in range(2)} | {f"fake/f_{i}.mp4": _video_bytes(True, 300 + i) for i in range(2)}
    r = client.post(f"{API}/datasets/my-clips/files", headers=admin, files=[("files", ("c.zip", _zip(files), "application/zip"))])
    assert r.status_code == 201, r.text
    assert client.get(f"{API}/datasets/my-clips", headers=admin).json()["counts"]["video"]["fake"] == 2
    pf = client.post(f"{API}/training/preflight", headers=admin, json={"data_type": "video", "datasets": ["my-clips"], "model_source": "local"}).json()
    assert "checks" in pf and all({"level", "title"} <= set(c) for c in pf["checks"])
    empty = client.post(f"{API}/training/preflight", headers=admin, json={"data_type": "video", "datasets": []}).json()
    assert empty["ok"] is False
    # model access: save a token, it is masked, then remove it
    put = client.put(f"{API}/models/access", headers=admin, json={"tokens": {"default": "hf_secretsecretsecret1234"}, "timeout_seconds": 20})
    assert put.status_code == 200 and "hf_secretsecretsecret1234" not in put.text
    st = client.get(f"{API}/models/access", headers=admin)
    assert "hf_secretsecretsecret1234" not in st.text and any(s["token_set"] for s in st.json()["scopes"])
    assert client.get(f"{API}/models/access", headers=ana_headers(client, admin)).status_code == 403
    client.put(f"{API}/models/access", headers=admin, json={"tokens": {"default": ""}})
    lim = client.get(f"{API}/system/limits", headers=admin).json()
    assert lim["large_dataset_files"] > 0 and "real" in lim["real_aliases"]
    assert client.delete(f"{API}/datasets/my-clips", headers=admin).status_code == 200


def ana_headers(client, admin):
    client.post(f"{API}/users", headers=admin, json={"username": "ana2", "password": "Passw0rd!x", "role": "analyst", "must_change_password": False})
    tok = client.post(f"{API}/auth/login", json={"username": "ana2", "password": "Passw0rd!x"}).json()["access_token"]
    return {"Authorization": f"Bearer {tok}"}


def test_zip_partial_sort_and_auto_models(client, admin):
    """ZIPs are labelled from their own name; a partial sort keeps N per class; auto-download status is exposed."""
    r = client.post(f"{API}/datasets", headers=admin, json={"name": "Zip Feed", "data_type": "video"})
    assert r.status_code == 201
    for lab in ("real", "fake"):
        files = {f"clips/{lab[0]}_{i}.mp4": _video_bytes(lab == "fake", 400 + i + (50 if lab == "fake" else 0)) for i in range(4)}
        up = client.post(f"{API}/datasets/zip-feed/files", headers=admin,
                         files=[("files", (f"train_{lab}.zip", _zip(files), "application/zip"))])
        assert up.status_code == 201, up.text
    s = client.post(f"{API}/datasets/zip-feed/sort", headers=admin,
                    params={"wait": "true", "rebuild": "true", "max_per_class": 2}).json()
    assert s["counts"]["video"]["real"] == 2 and s["counts"]["video"]["fake"] == 2, s
    m = client.get(f"{API}/models", headers=admin, params={"data_type": "video"}).json()
    assert "clip-vit-base-patch32" in m["auto"]["models"] and "missing" in m["auto"]


def test_roles_sessions_audit_and_lockout(client, admin):
    """Viewer is read-only, sessions can be ended, accounts locked/disabled, and everything lands in the audit log."""
    pw = "V1ewer-Secret-42"
    r = client.post(f"{API}/users", headers=admin, json={"username": "vera", "password": pw, "role": "viewer"})
    assert r.status_code == 201 and r.json()["must_change_password"] is True
    login = client.post(f"{API}/auth/login", json={"username": "vera", "password": pw}).json()
    v = {"Authorization": f"Bearer {login['access_token']}"}
    # must change the password first: everything but /auth is refused
    assert client.get(f"{API}/detectors", headers=v).status_code == 403
    new = "V1ewer-Better-77"
    assert client.post(f"{API}/auth/change-password", headers=v, json={"current_password": pw, "new_password": new}).status_code == 200
    assert client.get(f"{API}/detectors", headers=v).status_code == 200                      # read: fine
    assert client.post(f"{API}/datasets", headers=v, json={"name": "nope"}).status_code == 403   # write: refused
    assert client.get(f"{API}/users", headers=v).status_code == 403
    assert client.get(f"{API}/audit", headers=v).status_code == 403
    # sessions: two logins, end one
    t2 = client.post(f"{API}/auth/login", json={"username": "vera", "password": new}).json()["access_token"]
    v2 = {"Authorization": f"Bearer {t2}"}
    sess = client.get(f"{API}/auth/sessions", headers=v2).json()
    assert len(sess) >= 2 and sum(1 for s in sess if s["current"]) == 1
    other = next(s for s in sess if not s["current"])
    assert client.delete(f"{API}/auth/sessions/{other['id']}", headers=v2).status_code == 200
    assert client.post(f"{API}/auth/logout", headers=v2).status_code == 200
    assert client.get(f"{API}/auth/me", headers=v2).status_code == 401                        # signed out = token dead
    # admin ends all sessions and switches the account off
    t3 = client.post(f"{API}/auth/login", json={"username": "vera", "password": new}).json()["access_token"]
    assert client.delete(f"{API}/users/vera/sessions", headers=admin).status_code == 200
    assert client.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {t3}"}).status_code == 401
    assert client.patch(f"{API}/users/vera", headers=admin, json={"active": False}).status_code == 200
    assert client.post(f"{API}/auth/login", json={"username": "vera", "password": new}).status_code == 403
    # lockout after wrong passwords (kept in the database), then an admin unlocks
    client.patch(f"{API}/users/vera", headers=admin, json={"active": True})
    from server.config import get_server_settings
    for _ in range(get_server_settings().max_attempts):
        assert client.post(f"{API}/auth/login", json={"username": "vera", "password": "wrong-password-1"}).status_code == 401
    assert client.post(f"{API}/auth/login", json={"username": "vera", "password": new}).status_code == 429
    assert client.patch(f"{API}/users/vera", headers=admin, json={"unlock": True}).status_code == 200
    assert client.post(f"{API}/auth/login", json={"username": "vera", "password": new}).status_code == 200
    # the last admin cannot be switched off or demoted
    assert client.patch(f"{API}/users/admin", headers=admin, json={"role": "analyst"}).status_code == 400
    # the audit log saw it all, and holds no password
    log = client.get(f"{API}/audit", headers=admin, params={"limit": 500}).json()
    acts = {e["action"] for e in log["entries"]}
    assert {"auth.login", "auth.login_failed", "auth.logout", "user.create", "auth.password_change"} <= acts
    assert new not in str(log) and pw not in str(log)
    # security headers
    h = client.get(f"{API}/health").headers
    assert "default-src 'self'" in h["content-security-policy"] and h["x-frame-options"] == "DENY" and h["x-request-id"]


def test_rate_limit(client):
    from server import ratelimit
    key = ("login", "9.9.9.9")
    got = [ratelimit.hit(key, 3) for _ in range(5)]
    assert got[:3] == [0, 0, 0] and got[3] > 0


def test_dataset_audit(client, admin):
    r = client.get(f"{API}/datasets/sample/audit", headers=admin)
    assert r.status_code == 200, r.text
    a = r.json()
    assert a["n_files"] > 0 and a["findings"] and 0 <= a["leakage_risk"] <= 1
    assert client.get(f"{API}/datasets/no-such-set/audit", headers=admin).status_code == 404


def test_assets_and_cleanup(client, admin):
    a = client.get(f"{API}/assets", headers=admin).json()
    assert {"datasets", "runs", "reports", "analyses", "detectors", "models", "jobs", "temp"} <= set(a)
    assert any(d["id"] == "sample" and d["can"] for d in a["datasets"]) and a["runs"]
    assert client.delete(f"{API}/assets/nonsense/x", headers=admin).status_code == 404
    assert client.delete(f"{API}/assets/runs/..%2F..%2Fetc", headers=admin).status_code in (400, 404)
    # extracted / sorted copies of a dataset can go; the uploaded files stay and the dataset can be sorted again
    r = client.delete(f"{API}/assets/dataset-extracted/sample", headers=admin)
    assert r.status_code == 200
    assert client.delete(f"{API}/assets/dataset-sorted/test", headers=admin).status_code == 200
    d = client.get(f"{API}/datasets/test", headers=admin).json()
    assert d["raw_files"] and not d["sorted"]
    s = client.post(f"{API}/datasets/test/sort", headers=admin, params={"wait": True})
    assert s.status_code == 200
    run = a["runs"][-1]["id"]
    assert client.delete(f"{API}/assets/runs/{run}", headers=admin).status_code == 200
    assert client.get(f"{API}/predictions/{run}/analysis", headers=admin).status_code in (404, 400)
    job = next(j for j in client.get(f"{API}/assets", headers=admin).json()["jobs"] if j["can"])
    assert client.delete(f"{API}/assets/jobs/{job['id']}", headers=admin).status_code == 200
    assert client.post(f"{API}/assets/clean-temp", headers=admin).status_code == 200


def test_model_weights_check(tmp_path, monkeypatch):
    """A cut-off or missing weights file is not treated as a usable local copy (so it is repaired, not trusted)."""
    import json, struct
    from aivd import model_registry as mr
    monkeypatch.delenv("AIVD_OFFLINE_TEST", raising=False)
    hdr = json.dumps({"w": {"dtype": "F32", "shape": [2], "data_offsets": [0, 8]}}).encode()
    good = struct.pack("<Q", len(hdr)) + hdr + b"\0" * 8
    d = tmp_path / "m"
    d.mkdir()
    (d / "config.json").write_text("{}")
    (d / "model.safetensors").write_bytes(good[:-3])                 # cut off
    f, problem = mr.usable_weights(d)
    assert f is None and "incomplete" in problem
    (d / "model.safetensors").write_bytes(good)
    assert mr.usable_weights(d)[0] is not None
    (d / "model.safetensors").unlink()
    (d / "pytorch_model.bin").write_bytes(b"x")
    monkeypatch.setattr(mr, "_torch_allows_bin_cached", lambda: False)
    assert mr.usable_weights(d)[0] is None and "2.6" in mr.usable_weights(d)[1]


def test_check_before_download(tmp_path, monkeypatch):
    """A complete local copy is used as it is: nothing is downloaded."""
    from aivd import model_registry as mr
    monkeypatch.setenv("AIVD_OFFLINE_TEST", "1")
    mr.local_path("gpt2").mkdir(parents=True, exist_ok=True)
    (mr.local_path("gpt2") / "config.json").write_text("{}")
    (mr.local_path("gpt2") / "model.safetensors").write_bytes(b"x")
    monkeypatch.setattr(mr, "download", lambda *a, **k: (_ for _ in ()).throw(AssertionError("must not download")))
    msgs = []
    assert mr.check_and_prepare("gpt2", True, msgs.append) == "ready"
    assert "nothing to download" in msgs[0]
    mr.remove_local("gpt2")


def test_zip_extraction_chooses_before_extracting(tmp_path):
    import zipfile
    from aivd import organize as org
    from aivd.config import get_settings
    z = tmp_path / "set.zip"
    with zipfile.ZipFile(z, "w") as zf:
        for i in range(40):
            zf.writestr(f"data/Real/r_{i}.jpg", b"R" * (100 + i))
            zf.writestr(f"data/Fake/f_{i}.jpg", b"F" * (100 + i))
        zf.writestr("data/notes.pdf", b"x" * 1000)
    out = tmp_path / "out"
    st = org._extract_zip(z, out, get_settings(), True, 5)
    got = sorted(p.parent.name for p in out.rglob("*.jpg"))
    assert got.count("Real") == 5 and got.count("Fake") == 5 and not list(out.rglob("*.pdf"))
    assert st["capped"] == 70


def test_model_check_endpoint(client, admin):
    c = client.get(f"{API}/models/clip-vit-base-patch32/check", headers=admin)
    assert c.status_code == 200
    d = c.json()
    assert d["local"] == d["offline_ready"] and d["action"] in ("use_local", "copy_cache", "repair", "download")
    if d["local"]:
        assert d["path"] and d["size_mb"] >= 0 and "nothing is downloaded" in d["message"]
    assert client.get(f"{API}/models/no-such/check", headers=admin).status_code == 404
    pf = client.post(f"{API}/training/preflight", headers=admin,
                     json={"data_type": "video", "datasets": ["sample"], "pretrained_model": "clip-vit-base-patch16",
                           "model_source": "local"}).json()
    assert any(c["level"] == "error" and "local copy" in c["title"] for c in pf["checks"])   # local only: never downloads


def test_large_folder_is_added_as_partial_set(client, admin, tmp_path):
    import json as _json
    from aivd.config import CONFIG_DIR
    big = tmp_path / "bigfolder"
    for k in ("real", "fake"):
        (big / k).mkdir(parents=True)
        for i in range(12):
            (big / k / f"{k}_{i}.jpg").write_bytes(bytes([i + 1]) * (200 + i))
    cfg = CONFIG_DIR / "server.json"
    before = cfg.read_text(encoding="utf-8")
    try:
        r = client.put(f"{API}/system/training-guidance", headers=admin, json={"large_dataset_files": 10})
        assert r.status_code == 200
        assert client.get(f"{API}/system/limits", headers=admin).json()["folder_auto_partial"] is False
        # a large folder is NEVER cut on its own: it warns and imports everything unless the user chose a size
        ds = client.post(f"{API}/datasets", headers=admin, json={"name": "bigfolder-full", "data_type": "image"}).json()
        j = client.post(f"{API}/datasets/{ds['id']}/import", headers=admin, json={"path": str(big)}).json()
        assert "max_per_class" not in j["params"] and "large folder" in j["params"]["large_folder"]["message"]
        assert wait(client, admin, j["id"])["status"] == "succeeded"
        raw = client.get(f"{API}/datasets/{ds['id']}", headers=admin).json()["raw_files"]
        assert (len(raw) if isinstance(raw, list) else raw) == 24, raw
        # the user chose a partial import of 3 files per class
        ds2 = client.post(f"{API}/datasets", headers=admin, json={"name": "bigfolder-part", "data_type": "image"}).json()
        j2 = client.post(f"{API}/datasets/{ds2['id']}/import", headers=admin, json={"path": str(big), "max_per_class": 3}).json()
        assert j2["params"]["max_per_class"] == 3 and "large_folder" not in j2["params"]
        assert wait(client, admin, j2["id"])["status"] == "succeeded"
        raw = client.get(f"{API}/datasets/{ds2['id']}", headers=admin).json()["raw_files"]
        assert (len(raw) if isinstance(raw, list) else raw) == 6, raw
    finally:
        cfg.write_text(before, encoding="utf-8")


def test_assets_answers_fast_and_sizes_arrive(client, admin):
    import time
    t0 = time.time()
    a = client.get(f"{API}/assets", headers=admin).json()
    assert time.time() - t0 < 2.0
    assert "pending" in a
    for _ in range(40):                                    # sizes are measured in the background
        if client.get(f"{API}/assets", headers=admin).json()["pending"] == 0:
            break
        time.sleep(0.25)
    b = client.get(f"{API}/assets", headers=admin).json()
    assert b["pending"] == 0 and all(d["raw_mb"] is not None for d in b["datasets"])


def test_zip_import_partial_set(client, admin, tmp_path):
    import zipfile
    z = tmp_path / "bigzip.zip"
    with zipfile.ZipFile(z, "w") as zf:
        for i in range(30):
            zf.writestr(f"d/real/r_{i}.jpg", bytes([i + 1]) * (300 + i))
            zf.writestr(f"d/fake/f_{i}.jpg", bytes([i + 100]) * (300 + i))
    ds = client.post(f"{API}/datasets", headers=admin, json={"name": "zip-partial", "data_type": "image"}).json()
    j = client.post(f"{API}/datasets/{ds['id']}/import", headers=admin, json={"path": str(z), "max_per_class": 4}).json()
    assert j["params"]["max_per_class"] == 4
    assert wait(client, admin, j["id"])["status"] == "succeeded"
    c = client.get(f"{API}/datasets/{ds['id']}", headers=admin).json()["counts"]["image"]
    assert c["real"] == 4 and c["fake"] == 4, c
    lim = client.get(f"{API}/system/limits", headers=admin).json()
    assert lim["zip_prompt_mb"] >= 1


def test_job_lanes_do_not_block_each_other(client, admin):
    from server import jobs
    assert jobs.lane_of("training") != jobs.lane_of("prediction") != jobs.lane_of("data_import")
    q = client.get(f"{API}/jobs/queue", headers=admin).json()
    assert set(q) == {"training", "prediction", "light"} and all(v["size"] >= 1 for v in q.values())
    assert jobs.thread_budget("training") >= 1


def test_train_and_test_tags(client, admin):
    """Datasets are tagged train or test; each page only offers the right ones, and the server refuses the wrong use."""
    ds = {d["id"]: d for d in client.get(f"{API}/datasets", headers=admin).json()}
    assert ds["test"]["purpose"] == "test" and ds["sample"]["purpose"] == "train"
    only_test = {d["id"] for d in client.get(f"{API}/datasets", headers=admin, params={"purpose": "test"}).json()}
    only_train = {d["id"] for d in client.get(f"{API}/datasets", headers=admin, params={"purpose": "train"}).json()}
    assert "test" in only_test and "sample" not in only_test and "sample" in only_train and "test" not in only_train
    r = client.post(f"{API}/training", headers=admin, json={"data_type": "video", "datasets": ["test"]})
    assert r.status_code == 400 and "tagged as test" in r.text
    r = client.post(f"{API}/predictions", headers=admin, json={"source": "datasets", "datasets": ["sample"]})
    assert r.status_code == 400 and "tagged as train" in r.text
    p = client.post(f"{API}/projects", headers=admin, json={"name": "tag check"}).json()
    r = client.post(f"{API}/projects/{p['id']}/import", headers=admin, json={"source": "dataset", "dataset": "sample"})
    assert r.status_code == 400 and "tagged as train" in r.text
    # the tag can be changed (and is shown back)
    assert client.patch(f"{API}/datasets/train", headers=admin, json={"purpose": "test"}).json()["purpose"] == "test"
    assert client.patch(f"{API}/datasets/train", headers=admin, json={"purpose": "train"}).json()["purpose"] == "train"


def test_profile_page_api(client, admin):
    r = client.get(f"{API}/auth/profile", headers=admin)
    assert r.status_code == 200
    p = r.json()
    assert p["user"]["username"] == "admin" and {"datasets", "jobs", "reports", "sessions"} <= set(p["stats"])
    assert p["security"]["has_password"] and len(p["all_roles"]) == 3 and isinstance(p["recent"], list)
    u = client.patch(f"{API}/auth/profile", headers=admin, json={
        "full_name": "Test Admin", "email": "admin@example.com", "job_title": "Lead", "organisation": "Team Phoenix",
        "bio": "Builds detectors", "timezone": "Asia/Kolkata", "avatar_color": "teal",
        "prefs": {"theme": "dark", "accent": "indigo", "formats": ["pdf", "csv"], "page_size": 100}})
    assert u.status_code == 200, u.text
    me = client.get(f"{API}/auth/me", headers=admin).json()
    assert me["job_title"] == "Lead" and me["avatar_color"] == "teal" and me["prefs"]["accent"] == "indigo"
    # bad input is refused with a clear message; the role can never be changed here
    assert client.patch(f"{API}/auth/profile", headers=admin, json={"email": "nonsense"}).status_code == 400
    assert client.patch(f"{API}/auth/profile", headers=admin, json={"avatar_color": "green"}).status_code == 400
    assert client.patch(f"{API}/auth/profile", headers=admin, json={"prefs": {"theme": "blue"}}).status_code == 400
    client.patch(f"{API}/auth/profile", headers=admin, json={"role": "viewer"})
    assert client.get(f"{API}/auth/me", headers=admin).json()["role"] == "admin"


def test_training_survives_a_damaged_cache(tmp_path):
    """A half-written feature cache (a stopped run) must never make training fail."""
    import sys
    from aivd.config import PROJECT_DIR
    sys.path.insert(0, str(PROJECT_DIR))
    from tools.train import FeatureCache
    d = tmp_path / "m"
    (d / "feature_cache").mkdir(parents=True)
    (d / "feature_cache.joblib").write_bytes(b"\x80\x04")                 # the exact failure seen: EOFError on load
    (d / "feature_cache" / "part-000001.joblib").write_bytes(b"garbage")
    c = FeatureCache(d)
    assert len(c.data) == 0
    item = {"filename": "a.jpg", "meta": {}, "features": {"x": 1.0}, "embeddings": {"clip": {"mean": [1.0, 2.0], "frames": [[1, 2]] * 9}}, "errors": []}
    c.add("k1", item); c.flush(force=True)
    c2 = FeatureCache(d)
    assert "k1" in c2 and "frames" not in c2["k1"]["embeddings"]["clip"]          # slim, and saved in its own shard
    assert (d / "feature_cache.joblib.damaged").exists()


def test_folder_upload_is_not_stopped_by_the_api_rate_limit(client, admin):
    """A folder of many small files is thousands of upload requests: they have their own, larger allowance, so the
    pages (datasets, home, train) keep working during the upload and the upload is not cut off."""
    from server import ratelimit
    from server.config import get_server_settings
    cfg = get_server_settings()
    assert cfg.upload_rate > cfg.api_rate
    ip = "testclient"
    ratelimit._win[("api", ip)] = [__import__("time").time(), cfg.api_rate + 1]       # the page bucket is full
    try:
        up = client.post(f"{API}/uploads", headers=admin, json={"filename": "a.txt", "size": 5, "target": "dataset",
                                                                "task": "no-such-dataset"})
        assert up.status_code != 429                                                   # uploads use their own bucket
        assert client.get(f"{API}/datasets", headers=admin).status_code == 429          # pages still limited
    finally:
        ratelimit._win.pop(("api", ip), None)
    assert client.get(f"{API}/datasets", headers=admin).status_code == 200


def test_inside_refuses_escapes_but_accepts_new_files(tmp_path):
    """Path check used for every upload: '..', other folders and links that lead out are refused, ordinary new files pass."""
    import os
    from fastapi import HTTPException
    from server.util import inside
    base = tmp_path / "raw"
    base.mkdir()
    assert inside(base, base / "a" / "b" / ("x" * 150 + ".mp4.mp4_frame_90_face_0.jpg"))
    for bad in (base / ".." / "x", tmp_path / "other", base / "a" / ".." / ".." / "y"):
        with pytest.raises(HTTPException):
            inside(base, bad)
    try:
        os.symlink(tmp_path, base / "lnk")
    except (OSError, NotImplementedError):
        return                                                   # links need rights on Windows: nothing more to check
    for bad in (base / "lnk", base / "lnk" / "other"):
        with pytest.raises(HTTPException):
            inside(base, bad)


def test_big_dataset_lists_stay_fast_and_counts_follow_changes(client, admin):
    """Lists use remembered file counts (no walk over every raw file) and notice when files are added or deleted;
    jobs say what kind of data they work on."""
    from PIL import Image
    from server import datasets as lib, jobs as jobs_mod
    d = client.post(f"{API}/datasets", headers=admin, json={"name": "perf images", "data_type": "image", "purpose": "train"}).json()

    def jpg(i, fake):
        b = io.BytesIO()
        Image.new("RGB", (16, 16), (i * 7 % 255, 90 if fake else 200, 30)).save(b, "JPEG")
        return b.getvalue() + str(i).encode()
    files = {f"real/r{i}.jpg": jpg(i, False) for i in range(6)} | {f"fake/f{i}.jpg": jpg(100 + i, True) for i in range(6)}
    assert client.post(f"{API}/datasets/{d['id']}/files", headers=admin, files=[("files", ("a.zip", _zip(files)))]).status_code == 201

    def row():
        return next(x for x in client.get(f"{API}/datasets", headers=admin).json() if x["id"] == d["id"])
    first = row()
    assert first["raw_files_count"] == 1 and "raw_stats" not in first and first["raw_files"] == []     # list: no file listing
    stored = lib.get(d["id"])["raw_stats"]                          # remembered in the record
    assert stored["n"] == 1
    calls = []
    real_scan = lib._scan_local
    from server.storage import get_storage
    local = get_storage().name == "local"
    lib._scan_local = lambda *a, **k: (calls.append(1), real_scan(*a, **k))[1]
    try:
        for _ in range(3):
            assert row()["raw_files_count"] == 1
        assert not calls                                            # three lists, no scan
        assert client.post(f"{API}/datasets/{d['id']}/files", headers=admin, files=[("files", ("b.txt", b"hello"))]).status_code == 201
        assert row()["raw_files_count"] == 2 and (calls or not local)   # a change is noticed
    finally:
        lib._scan_local = real_scan
    detail = client.get(f"{API}/datasets/{d['id']}", headers=admin).json()
    assert len(detail["raw_files"]) == 2 and detail["raw_files_count"] == 2
    assert jobs_mod.data_type_of({"kind": "training", "params": {"data_type": "image"}}) == "image"
    assert jobs_mod.data_type_of({"kind": "data_sort", "params": {"dataset": d["id"]}}) == "mixed"   # images plus the text file
    assert jobs_mod.data_type_of({"kind": "model_download", "params": {"model_id": "x"}}) is None
    assert all("data_type" in j for j in client.get(f"{API}/jobs", headers=admin).json())


def _fake_kaggle(tmp_path):
    """A tiny local copy of the Kaggle API (view + download), so the import is tested without internet or a real account."""
    import http.server
    import threading

    import cv2
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for cls in ("real", "fake"):
            for i in range(6):
                ok, png = cv2.imencode(".png", np.random.default_rng(i + (50 if cls == "fake" else 0)).integers(0, 255, (48, 48, 3), dtype=np.uint8))
                zf.writestr(f"pics/{cls}/{cls}_{i}.png", png.tobytes())
        zf.writestr("../evil.txt", b"x")                                   # must be skipped, never written outside
    data, seen = buf.getvalue(), []

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            seen.append((self.path, self.headers.get("Authorization")))
            if not self.headers.get("Authorization"):
                self.send_response(401); self.end_headers(); return
            if self.path.startswith("/datasets/view/me/pics"):
                body = b'{"title":"Pics","totalBytes":%d,"licenseName":"CC0"}' % len(data)
                self.send_response(200); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
            elif self.path.startswith("/datasets/list"):
                self.send_response(200); self.send_header("Content-Length", "2"); self.end_headers(); self.wfile.write(b"[]")
            elif self.path.startswith("/datasets/download/me/pics"):
                self.send_response(200); self.send_header("Content-Length", str(len(data))); self.end_headers(); self.wfile.write(data)
            else:
                self.send_response(404); self.end_headers()
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, seen


def test_kaggle_import_with_a_local_copy_of_the_api(client, admin, tmp_path, monkeypatch):
    """Check, full and partial download from 'Kaggle' (a local stand-in): sign-in is read from the environment, never shown,
    the files are sorted into real/fake, and a ZIP entry that points outside the folder is skipped."""
    from aivd import kaggle
    assert kaggle.parse_ref("https://www.kaggle.com/datasets/me/pics/versions/3")["version"] == 3
    assert kaggle.parse_ref("me/pics")["ref"] == "me/pics" and kaggle.parse_ref("competition:titanic")["kind"] == "competition"
    for bad in ("", "nonsense", "https://example.com/datasets/a/b", "https://www.kaggle.com/models/a/b"):
        with pytest.raises(kaggle.KaggleError):
            kaggle.parse_ref(bad)
    srv, seen = _fake_kaggle(tmp_path)
    monkeypatch.setenv("AIVD_KAGGLE_URL", f"http://127.0.0.1:{srv.server_address[1]}")
    monkeypatch.setenv("KAGGLE_CONFIG_DIR", str(tmp_path / "nokaggle"))
    for k in ("KAGGLE_USERNAME", "KAGGLE_KEY", "KAGGLE_API_TOKEN"):
        monkeypatch.delenv(k, raising=False)
    try:
        st = client.get(f"{API}/datasets/kaggle/status", headers=admin).json()
        assert st["configured"] is False
        d = client.post(f"{API}/datasets", headers=admin, json={"name": "Kaggle pics", "data_type": "image", "purpose": "train"}).json()
        r = client.post(f"{API}/datasets/{d['id']}/kaggle", headers=admin, json={"ref": "me/pics"})
        assert r.status_code == 400 and "KAGGLE_API_TOKEN" in r.json()["detail"]          # tells how to sign in
        monkeypatch.setenv("KAGGLE_USERNAME", "someone")
        monkeypatch.setenv("KAGGLE_KEY", "s3cret-key-value")
        st = client.get(f"{API}/datasets/kaggle/status", headers=admin).json()
        assert st["configured"] is True and "s3cret" not in str(st) and "KAGGLE_API_TOKEN" in st["env"][0]
        assert "someone" in st["masked"] and "s3cret" not in st["masked"]
        assert client.post(f"{API}/datasets/kaggle/test", headers=admin).json()["ok"] is True       # one signed-in question to Kaggle
        chk = client.post(f"{API}/datasets/kaggle/check", headers=admin, json={"ref": "me/pics"})
        assert chk.status_code == 200 and chk.json()["title"] == "Pics" and chk.json()["license"] == "CC0"
        assert client.post(f"{API}/datasets/kaggle/check", headers=admin, json={"ref": "me/missing"}).status_code == 400
        assert client.post(f"{API}/datasets/kaggle/check", headers=admin, json={"ref": "bad ref"}).status_code == 400
        j = client.post(f"{API}/datasets/{d['id']}/kaggle", headers=admin, json={"ref": "me/pics", "max_per_class": 3})
        assert j.status_code == 202
        job = wait(client, admin, j.json()["id"])
        assert job["status"] == "succeeded", job
        log = client.get(f"{API}/jobs/{j.json()['id']}/log", headers=admin).json()["text"]
        assert "STEP 2/4" in log and "outside the folder" in log
        assert "s3cret" not in log and "someone" not in log                                # the sign-in is never logged
        s = client.get(f"{API}/datasets/{d['id']}", headers=admin).json()
        c = s["counts"]["image"]
        assert c["real"] == 3 and c["fake"] == 3, s["counts"]
        assert not list(__import__("pathlib").Path(".").rglob("evil.txt"))
        assert job.get("data_type") in ("image", "mixed")
        # the same download into a project (the Projects page): files land in the project, no sorting step
        pj = client.post(f"{API}/projects", headers=admin, json={"name": "kaggle project"}).json()
        jp = client.post(f"{API}/projects/{pj['id']}/kaggle", headers=admin, json={"ref": "me/pics", "max_per_class": 2})
        assert jp.status_code == 202, jp.text
        assert wait(client, admin, jp.json()["id"])["status"] == "succeeded"
        files = client.get(f"{API}/projects/{pj['id']}/files", headers=admin).json()
        assert len(files["files"] if isinstance(files, dict) else files) == 4
        assert client.post(f"{API}/projects/{pj['id']}/kaggle", headers=admin, json={"ref": "bad ref"}).status_code == 400
        assert all(a for _, a in seen)                                                     # every request was signed in
    finally:
        srv.shutdown()


def _png(seed: int) -> bytes:
    import cv2
    return cv2.imencode(".png", np.random.default_rng(seed).integers(0, 255, (40, 40, 3), dtype=np.uint8))[1].tobytes()


def _make_archive_tree(root):
    """zip, tar, tar.gz, tgz, tar.bz2, tar.xz and a single .gz, nested inside each other and inside sub folders."""
    import gzip
    import tarfile
    from pathlib import Path
    root = Path(root)
    (root / "sub" / "sub2").mkdir(parents=True)

    def add_tar(path, mode, files):
        with tarfile.open(path, mode) as t:
            for name, data in files.items():
                ti = tarfile.TarInfo(name)
                ti.size = len(data)
                t.addfile(ti, io.BytesIO(data))
    inner_zip = io.BytesIO()
    with zipfile.ZipFile(inner_zip, "w") as z:
        for i in range(4):
            z.writestr(f"fake/f{i}.png", _png(100 + i))
    deep = root / "deep.tar.bz2"
    add_tar(deep, "w:bz2", {f"fake/g{i}.png": _png(200 + i) for i in range(2)})
    add_tar(root / "outer.tar.gz", "w:gz", {**{f"real/r{i}.png": _png(i) for i in range(4)},
                                            "fake_inner.zip": inner_zip.getvalue(), "deep/more.tar.bz2": deep.read_bytes()})
    deep.unlink()
    add_tar(root / "sub" / "sub2" / "x.tar.xz", "w:xz", {"real/r10.png": _png(10)})
    add_tar(root / "plain.tar", "w", {"real/r11.png": _png(11)})
    add_tar(root / "short.tgz", "w:gz", {"fake/h0.png": _png(300)})
    with gzip.open(root / "sub" / "fake_single.png.gz", "wb") as f:
        f.write(_png(400))
    # unsafe: '..' path and a link must never be written outside
    with tarfile.open(root / "evil.tar", "w") as t:
        d = _png(500)
        ti = tarfile.TarInfo("../evil_escape.png"); ti.size = len(d); t.addfile(ti, io.BytesIO(d))
        ln = tarfile.TarInfo("real/link.png"); ln.type = tarfile.SYMTYPE; ln.linkname = "/etc/passwd"; t.addfile(ln)
    (root / "broken.tar.gz").write_bytes(b"\x1f\x8b\x08 not really")
    (root / "old.7z").write_bytes(b"7z\xbc\xaf\x27\x1c junk")
    return 4 + 1 + 1, 4 + 2 + 1 + 1                             # real, fake that must be found (the link and '../' entries are not)


def test_archives_of_any_format_are_unpacked_recursively_for_train_and_test(client, admin, tmp_path):
    """zip / tar / tar.gz / tgz / tar.bz2 / tar.xz / single .gz, in sub folders and inside each other, for train AND test data;
    unsafe entries are skipped, damaged and unsupported files are reported and do not stop the rest."""
    from aivd import archives
    from pathlib import Path
    src = tmp_path / "bundle"
    real, fake = _make_archive_tree(src)
    assert archives.sniff(src / "outer.tar.gz") == "gz" and archives.sniff(src / "plain.tar") == "tar"
    assert archives.name_suffix("a.TAR.GZ") == ".tar.gz" and archives.archive_stem("a.tar.bz2") == "a"
    with pytest.raises(archives.ArchiveError):
        archives.open_archive(src / "old.7z")
    with pytest.raises(archives.ArchiveError):
        archives.open_archive(src / "broken.tar.gz").entries()
    renamed = tmp_path / "no_extension_file"                    # the first bytes decide, not the name
    renamed.write_bytes((src / "short.tgz").read_bytes())
    assert [e.filename for e in archives.open_archive(renamed).entries()] == ["fake/h0.png"]
    for purpose in ("train", "test"):
        d = client.post(f"{API}/datasets", headers=admin, json={"name": f"Archives {purpose}", "data_type": "image", "purpose": purpose}).json()
        j = client.post(f"{API}/datasets/{d['id']}/import", headers=admin, json={"path": str(src), "all_files": True})
        assert j.status_code == 202, j.text
        job = wait(client, admin, j.json()["id"])
        assert job["status"] == "succeeded", job
        log = client.get(f"{API}/jobs/{j.json()['id']}/log", headers=admin).json()["text"]
        assert "broken.tar.gz" in log and "skipped" in log                     # a damaged archive is reported, not fatal
        c = client.get(f"{API}/datasets/{d['id']}", headers=admin).json()["counts"]["image"]
        assert (c["real"], c["fake"]) == (real, fake), (purpose, c, log[-1500:])
    assert not list(Path(".").rglob("evil_escape.png"))


def test_projects_unpack_tar_archives_too(client, admin, tmp_path):
    from server import projects
    from aivd.archives import find_archives
    src = tmp_path / "p"
    _make_archive_tree(src)
    names = [p.name for p in find_archives(src)]
    assert {"outer.tar.gz", "plain.tar", "short.tgz", "x.tar.xz", "fake_single.png.gz", "evil.tar"} <= set(names)


def test_evidence_is_made_in_parallel_cached_and_isolated(tmp_path):
    """aivd/evidence.py with a small stand-in for the CLIP model: pictures and heatmaps for several files at once,
    a second run comes from the cache, a changed file is drawn again, one bad file does not stop the others."""
    import cv2
    import pandas as pd
    import shutil
    import torch
    from aivd import evidence
    from aivd.extract import load_context

    class Proc:
        image_mean, image_std = [0.5, 0.5, 0.5], [0.25, 0.25, 0.25]

    th = torch

    class StubClip:
        kind, processor = "embedding", Proc()
        torch = th

        def pixel_values(self, frames):
            return torch.stack([torch.from_numpy(cv2.resize(f, (224, 224))[..., ::-1].copy().astype("float32") / 255).permute(2, 0, 1) for f in frames])

        def embed_pixels(self, pix):
            return torch.nn.functional.adaptive_avg_pool2d(pix, 2).flatten(1).numpy()

    class StubDet:
        uses_embedding, embedding_key = True, "clip"

        def frame_scores(self, emb):
            return 1 / (1 + np.exp(-np.asarray(emb).sum(axis=1)))

        def explain_many(self, items, top_k=7):
            return [pd.DataFrame({"feature": ["a", "b"], "label": ["A", "B"], "group": ["g", "g"], "meaning": ["m", "m"],
                                  "value": [1.0, 2.0], "shap": [0.3, -0.1]}) for _ in items]

    ext, det = StubClip(), StubDet()
    files = []
    for i in range(3):
        p = tmp_path / f"v{i}.mp4"
        p.write_bytes(_video_bytes(i % 2 == 0, i))
        files.append(p)
    ip = tmp_path / "pic.png"
    ip.write_bytes(_png(7))
    files.append(ip)
    items, rows = {}, []
    for n, p in enumerate(files, 1):
        mod = "image" if p.suffix == ".png" else "video"
        frames = load_context(p, mod).frames
        emb = np.stack([np.asarray(ext.embed_pixels(ext.pixel_values([f]))[0]) for f in frames])
        items[p.name] = {"filename": p.name, "path": str(p), "modality": mod, "embeddings": {"clip": {"frames": emb}}}
        rows.append((n, {"filename": p.name, "p_fake": 0.7, "verdict": "Likely AI-generated"}))
    rows.append((len(rows) + 1, {"filename": "ghost.mp4", "p_fake": 0.5, "verdict": "Uncertain", "note": "unreadable"}))
    engines = {"video": (det, [ext]), "image": (det, [ext])}
    opts = evidence.Options(workers=3, heatmap_frames=2, grid=4, cache=True)
    shutil.rmtree(evidence.cache_dir(), ignore_errors=True)
    out1 = evidence.collect(rows, items, engines, tmp_path / "s1", opts, log=lambda *_: None)
    ok = [e for e in out1 if e.error is None]
    assert len(ok) == 4 and out1[-1].error and "unreadable" in out1[-1].error
    for e in ok:
        assert e.png.exists() and not e.cached and e.shap is not None
        assert e.info["heat"] and (e.png.parent / e.info["tops"][-1]["image"]).exists()
        assert len(e.info["tops"]) == (1 if e.filename == "pic.png" else 2)                 # a picture has one frame
    out2 = evidence.collect(rows, items, engines, tmp_path / "s2", opts, log=lambda *_: None)     # a second report: from the cache
    assert [e.cached for e in out2[:4]] == [True] * 4
    assert all((tmp_path / "s2" / e.info["heat"]).exists() for e in out2[:4])
    assert out2[0].info["frame_scores"] == out1[0].info["frame_scores"]
    ip.write_bytes(_png(8))                                                                       # the file changed: drawn again
    out3 = evidence.collect(rows, items, engines, tmp_path / "s3", opts, log=lambda *_: None)
    assert [e.cached for e in out3[:4]] == [True, True, True, False]
    items["v1.mp4"]["path"] = str(tmp_path / "gone.mp4")                                          # one bad file never stops the rest
    out4 = evidence.collect(rows, items, engines, tmp_path / "s4", evidence.Options(workers=2, cache=False), log=lambda *_: None)
    assert out4[1].error and out4[0].png and out4[2].png
    shutil.rmtree(evidence.cache_dir(), ignore_errors=True)


def test_large_report_tables_are_written_quickly_and_correctly(tmp_path):
    import time
    from aivd.report import Doc
    from aivd import render
    D = Doc(fig_dir=tmp_path)
    rows = [[f"f{i}&<.jpg", "image", i / 3000, "Likely AI-generated", 0.1, 0.2] for i in range(3000)]
    t0 = time.time()
    D.table(["File", "Type", "p", "V", "F", "C"], rows, [5, 1.4, 1.6, 3.6, 1.8, 1.8], "all")
    D.save(tmp_path / "a.docx")
    render.to_pdf(D.blocks, tmp_path, tmp_path / "a.pdf", "T", None)
    render.to_pptx(D.blocks, tmp_path, tmp_path / "a.pptx", "T")
    assert time.time() - t0 < 30
    import docx
    tb = docx.Document(str(tmp_path / "a.docx")).tables[0]
    assert len(tb.rows) == 3001 and tb.rows[1].cells[0].text == "f0&<.jpg"
    from pptx import Presentation
    assert len(Presentation(str(tmp_path / "a.pptx")).slides) < 40


def test_models_already_on_this_computer_can_be_added(client, admin, tmp_path):
    """Point to a downloaded model folder: it joins the list, works offline, and the app never deletes the original."""
    import json as _json
    from aivd import model_registry as _mr
    for _id in ("my-clip", "my-gpt"):                  # a failed earlier run must not leave entries behind
        _mr.remove_custom(_id)
    root = tmp_path / "models"
    for name, mt in (("my-clip", "clip"), ("my-gpt", "gpt2")):
        d = root / name
        d.mkdir(parents=True)
        (d / "config.json").write_text(_json.dumps({"model_type": mt}))
        (d / "model.safetensors").write_bytes(b"x" * 100)
    (root / "empty").mkdir()
    (root / "empty" / "config.json").write_text("{}")
    sc = client.post(f"{API}/models/local/scan", headers=admin, json={"folder": str(root)}).json()
    got = {f["id"]: f for f in sc["found"]}
    assert got["my-clip"]["family"] == "clip" and got["my-clip"]["ok"] and got["my-gpt"]["family"] == "gpt2"
    assert not got["empty"]["ok"]
    r = client.post(f"{API}/models/local", headers=admin, json={"folder": str(root / "my-clip"), "mode": "link"})
    assert r.status_code == 201, r.text
    m = client.get(f"{API}/models/my-clip", headers=admin).json()
    assert m["downloaded"] and m["local_dir"] == str((root / "my-clip").resolve()) and m["family"] == "clip"
    assert "video" in m["data_types"] and not m["repo"]
    assert client.post(f"{API}/models/local", headers=admin, json={"folder": str(root / "my-clip")}).status_code == 409
    assert client.post(f"{API}/models/local", headers=admin, json={"folder": str(root / "empty")}).status_code == 400
    assert client.post(f"{API}/models/local", headers=admin, json={"folder": str(tmp_path / "nope")}).status_code == 400
    from aivd import model_registry as mr
    assert mr.resolve("my-clip", "auto") == str((root / "my-clip").resolve())
    c = client.post(f"{API}/models/local", headers=admin, json={"folder": str(root / "my-gpt"), "mode": "copy"})
    assert c.status_code == 201 and client.get(f"{API}/models/my-gpt", headers=admin).json()["downloaded"]
    assert not client.get(f"{API}/models/my-gpt", headers=admin).json().get("local_dir")
    # removing never touches the user's own folder
    assert client.delete(f"{API}/models/my-clip", headers=admin).status_code == 200
    assert (root / "my-clip" / "model.safetensors").exists()
    assert client.get(f"{API}/models/my-clip", headers=admin).status_code == 404
    assert client.delete(f"{API}/models/my-gpt", headers=admin).status_code == 200
    assert (root / "my-gpt" / "config.json").exists()
    assert client.get(f"{API}/models/clip-vit-base-patch32", headers=admin).status_code == 200


def test_folder_browser_and_deleting_downloaded_models(client, admin, tmp_path, monkeypatch):
    import json as _json
    root = tmp_path / "pick"
    (root / "a-model").mkdir(parents=True)
    (root / "a-model" / "config.json").write_text("{}")
    (root / "plain").mkdir()
    (root / "file.txt").write_text("x")
    top = client.get(f"{API}/models/local/browse", headers=admin).json()
    assert top["path"] == "" and top["entries"]
    r = client.get(f"{API}/models/local/browse", headers=admin, params={"path": str(root)}).json()
    names = {e["name"]: e for e in r["entries"]}
    assert set(names) == {"a-model", "plain"} and names["a-model"]["marker"] and not names["plain"]["marker"]
    assert r["parent"] == str(tmp_path)
    assert client.get(f"{API}/models/local/browse", headers=admin, params={"path": str(root / "file.txt")}).status_code == 400
    # deleting: the app's own copy goes, the Hugging Face cache copy only when asked
    from aivd import model_registry as mr
    hub = tmp_path / "hub"
    monkeypatch.setenv("HF_HUB_CACHE", str(hub))
    snap = hub / "models--distilbert--distilgpt2" / "snapshots" / "abc"
    snap.mkdir(parents=True)
    (snap / "config.json").write_text("{}")
    (snap / "model.safetensors").write_bytes(b"x" * 10)
    sp = mr.store_path("distilgpt2")
    sp.mkdir(parents=True, exist_ok=True)
    (sp / "config.json").write_text("{}")
    (sp / "model.safetensors").write_bytes(b"x" * 10)
    mr._INFO.clear()
    assert client.get(f"{API}/models/distilgpt2", headers=admin).json()["downloaded"]
    d = client.delete(f"{API}/models/distilgpt2/local", headers=admin)
    assert d.status_code == 200 and not sp.exists() and (hub / "models--distilbert--distilgpt2").exists()
    d = client.delete(f"{API}/models/distilgpt2/local", headers=admin, params={"include_cache": "true"})
    assert d.status_code == 200 and not (hub / "models--distilbert--distilgpt2").exists()
    assert client.get(f"{API}/models/distilgpt2", headers=admin).status_code == 200      # the catalogue entry stays


def test_zz_job_logs_show_progress_but_never_server_folders(client, admin):
    from pathlib import Path
    from server.util import redact_paths
    root = str(Path(__file__).resolve().parent.parent)
    assert root not in redact_paths(f"loading {root}/models/video/detector.joblib from C:\\Users\\me\\Downloads\\x\\clip.mp4")
    out = redact_paths("see https://huggingface.co/openai/clip and /var/data/uploads/a.zip and D:\\data\\b.mp4")
    assert "https://huggingface.co/openai/clip" in out and "/var/data" not in out and "D:\\" not in out and "a.zip" in out
    jobs_ = client.get(f"{API}/jobs", headers=admin, params={"limit": 20}).json()
    assert jobs_
    for j in jobs_:
        text = client.get(f"{API}/jobs/{j['id']}/log", headers=admin).json()["text"]
        assert root not in text and not any(l.startswith("$ ") for l in text.splitlines())
        assert root not in str(j.get("params")) + str(j.get("error"))


def test_folder_picker_is_os_aware_and_safe(client, admin, tmp_path):
    from aivd import fsbrowse as fb
    # Windows: bare drive, quoted "Copy as path", forward slashes, drives listed first
    assert fb.clean('"D:\\models\\clip"', "nt") == "D:\\models\\clip" and fb.clean("d:", "nt") == "d:\\"
    r = fb.roots("nt", home="C:\\Users\\me", drives=["C:\\", "D:\\"], exists=lambda p: p in ("C:\\Users\\me\\Downloads", "C:\\Users\\me\\OneDrive\\Documents"))
    names = [e["name"] for e in r]
    assert names[0] == "Home" and "Downloads" in names and "C:\\" in names and "D:\\" in names and "/" not in names
    assert [c["name"] for c in fb.crumbs("C:\\Users\\me\\Downloads", "nt")] == ["C:\\", "Users", "me", "Downloads"]
    assert fb.crumbs("C:\\Users\\me", "nt")[-1]["path"] == "C:\\Users\\me"
    # macOS and Linux: root, volumes / mounts / WSL drives
    mac = fb.roots("posix", home="/Users/me", exists=lambda p: p in ("/Volumes", "/Volumes/USB", "/Users/me/Downloads"), listdir=lambda b: ["USB", ".hidden"])
    assert {"/", "/Volumes/USB"} <= {e["path"] for e in mac} and "/Volumes/.hidden" not in {e["path"] for e in mac}
    lin = fb.roots("posix", home="/home/me", exists=lambda p: p in ("/mnt", "/mnt/c"), listdir=lambda b: ["c"])
    assert "/mnt/c" in {e["path"] for e in lin}
    assert [c["name"] for c in fb.crumbs("/home/me/models", "posix")] == ["/", "home", "me", "models"]
    # a real folder: folders first, hidden skipped, files only when asked, marker found, parent of the top is the drive list
    root = tmp_path / "pick"
    (root / "m1").mkdir(parents=True)
    (root / "m1" / "config.json").write_text("{}")
    (root / ".secret").mkdir()
    (root / "z.zip").write_bytes(b"PK")
    (root / "notes.txt").write_text("x")
    r = fb.browse(str(root), files=False, marker="config.json")
    assert [e["name"] for e in r["entries"]] == ["m1"] and r["entries"][0]["marker"] and r["parent"] == str(tmp_path)
    r = fb.browse(str(root), files=True)
    assert [e["name"] for e in r["entries"]] == ["m1", "notes.txt", "z.zip"] and next(e for e in r["entries"] if e["name"] == "z.zip")["archive"]
    assert fb.browse(str(root / "m1"), marker="config.json")["marker_here"]
    for bad in (str(tmp_path / "nope"), str(root / "z.zip")):
        try:
            fb.browse(bad)
            raise AssertionError("must fail")
        except (FileNotFoundError, NotADirectoryError):
            pass
    # the endpoint: administrators only, and a clear error for a missing folder
    ok = client.get(f"{API}/fs/browse", headers=admin, params={"path": str(root), "files": "true", "marker": "config.json"})
    assert ok.status_code == 200 and {e["name"] for e in ok.json()["entries"]} == {"m1", "notes.txt", "z.zip"} and ok.json()["sep"] in ("/", "\\")
    assert client.get(f"{API}/fs/browse", headers=admin).json()["entries"]
    assert client.get(f"{API}/fs/browse", headers=admin, params={"path": str(tmp_path / "nope")}).status_code == 400
    assert client.get(f"{API}/fs/browse").status_code in (401, 403)


def test_kaggle_sign_in_is_central_and_renamable(monkeypatch, tmp_path):
    """One place decides which environment variables hold the Kaggle token (configs/data_access.json), exactly like
    token_env for Hugging Face. The secret is read from the environment on every request and only a masked form is reported."""
    import json
    from aivd import config, kaggle
    for k in ("KAGGLE_USERNAME", "KAGGLE_KEY", "KAGGLE_API_TOKEN", "MY_KG_TOKEN"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("KAGGLE_CONFIG_DIR", str(tmp_path / "none"))
    assert kaggle.credentials() == {} and kaggle.status()["configured"] is False
    (tmp_path / "data_access.json").write_text(json.dumps({"kaggle": {"token_env": "MY_KG_TOKEN", "username_env": "bad name!"}}), encoding="utf-8")
    monkeypatch.setattr(config, "CONFIG_DIR", tmp_path)
    n = kaggle.env_names()
    assert n["token_env"] == "MY_KG_TOKEN" and n["username_env"] == "KAGGLE_USERNAME"      # a bad name is ignored
    monkeypatch.setenv("MY_KG_TOKEN", "KGAT_abcdefghijklmnop")
    c = kaggle.credentials()
    assert c["headers"]["Authorization"] == "Bearer KGAT_abcdefghijklmnop" and c["source"].endswith("MY_KG_TOKEN")
    st = kaggle.status()
    assert st["configured"] and "KGAT_abcdefghijklmnop" not in json.dumps(st) and st["masked"] == "KGA…mnop"


def test_model_families(client, admin):
    r = client.get(f"{API}/models/families", headers=admin).json()
    ids = {f["id"] for f in r["families"]}
    assert {"clip", "resnet", "vit", "wav2vec2", "gpt2"} <= ids
    assert {p["id"] for p in r["plugins"]} == {"clip_embedding", "audio_embedding", "text_perplexity"}
    body = {"id": "siglip-test", "label": "SigLIP", "plugin": "clip_embedding", "model_types": ["siglip"]}
    assert client.post(f"{API}/models/families", headers=admin, json=body).status_code == 201
    assert client.post(f"{API}/models/families", headers=admin, json=body).status_code == 409
    # a model of the new family can be added; the family cannot be removed while the model uses it
    m = {"id": "siglip-test-model", "label": "SigLIP test", "family": "siglip-test", "repo": "google/siglip-base-patch16-224"}
    added = client.post(f"{API}/models", headers=admin, json=m)
    assert added.status_code == 201 and added.json()["data_types"] == ["video", "image"]
    assert client.delete(f"{API}/models/families/siglip-test", headers=admin).status_code == 409
    assert client.delete(f"{API}/models/siglip-test-model", headers=admin).status_code == 200
    assert client.delete(f"{API}/models/families/siglip-test", headers=admin).status_code == 200
    assert client.delete(f"{API}/models/families/resnet", headers=admin).status_code == 409      # built-in
    assert client.post(f"{API}/models", headers=admin, json={**m, "family": "nope"}).status_code == 400
