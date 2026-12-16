"""
Download a dataset (or competition files) from Kaggle with its public REST API. No extra package is needed.

Sign-in: Kaggle gives every account an API key. The app reads it, in this order, from
  1. the environment variable KAGGLE_API_TOKEN                    (the newer "KGAT_..." access token)
  2. the environment variables KAGGLE_USERNAME and KAGGLE_KEY      (username + key)
  3. the files ~/.kaggle/access_token or ~/.kaggle/kaggle.json     (what "kaggle" itself uses; KAGGLE_CONFIG_DIR changes the folder)
The key is never written to the app's own files, to the log or to the database, and is never sent anywhere but Kaggle.
AIVD_KAGGLE_URL changes the address (used by the automated tests, which run against a small local copy of the API).
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from urllib.parse import urlparse

BASE = "https://www.kaggle.com/api/v1"


class KaggleError(RuntimeError):
    """A problem the user can fix; the message says how."""


def base_url() -> str:
    return os.environ.get("AIVD_KAGGLE_URL", BASE).rstrip("/")


def parse_ref(text: str) -> dict:
    """'owner/name', a dataset or competition web address, or 'competition:name' -> {"kind", "owner", "slug", "version", "ref"}."""
    t = (text or "").strip().strip("\"'")
    if not t:
        raise KaggleError("Type the Kaggle dataset, for example  zillow/zecon  or  https://www.kaggle.com/datasets/zillow/zecon")
    if t.lower().startswith("competition:"):
        slug = t.split(":", 1)[1].strip().strip("/")
        if not re.fullmatch(r"[A-Za-z0-9._-]+", slug):
            raise KaggleError(f"'{slug}' is not a competition name (it is the last part of kaggle.com/c/<name>)")
        return {"kind": "competition", "owner": None, "slug": slug, "version": None, "ref": f"competition:{slug}"}
    if "://" in t or t.lower().startswith("www.") or t.lower().startswith("kaggle.com"):
        u = urlparse(t if "://" in t else "https://" + t)
        if not (u.hostname or "").lower().endswith("kaggle.com"):
            raise KaggleError("Only kaggle.com addresses are accepted")
        parts = [p for p in u.path.split("/") if p]
        if parts[:1] == ["c"] and len(parts) >= 2:
            return parse_ref(f"competition:{parts[1]}")
        if parts[:1] == ["datasets"] and len(parts) >= 3:
            ver = None
            if "versions" in parts:
                i = parts.index("versions")
                ver = int(parts[i + 1]) if len(parts) > i + 1 and parts[i + 1].isdigit() else None
            t = f"{parts[1]}/{parts[2]}"
            return {"kind": "dataset", "owner": parts[1], "slug": parts[2], "version": ver, "ref": t}
        raise KaggleError("That address is not a Kaggle dataset page (it looks like kaggle.com/datasets/<owner>/<name>)")
    m = re.fullmatch(r"([A-Za-z0-9._-]+)/([A-Za-z0-9._-]+)", t)
    if not m:
        raise KaggleError(f"'{t}' is not a Kaggle dataset. Use owner/name, for example  zillow/zecon")
    return {"kind": "dataset", "owner": m.group(1), "slug": m.group(2), "version": None, "ref": t}


def _config_dir() -> Path:
    return Path(os.environ.get("KAGGLE_CONFIG_DIR") or (Path.home() / ".kaggle"))


def credentials() -> dict:
    """{"headers" or "auth", "source"} or {} when nothing is set up. Only the place is reported, never the key."""
    tok = os.environ.get("KAGGLE_API_TOKEN", "").strip()
    if tok:
        return {"headers": {"Authorization": f"Bearer {tok}"}, "source": "environment variable KAGGLE_API_TOKEN"}
    u, k = os.environ.get("KAGGLE_USERNAME", "").strip(), os.environ.get("KAGGLE_KEY", "").strip()
    if u and k:
        return {"auth": (u, k), "source": "environment variables KAGGLE_USERNAME and KAGGLE_KEY"}
    d = _config_dir()
    try:
        f = d / "access_token"
        if f.is_file() and f.read_text(encoding="utf-8").strip():
            return {"headers": {"Authorization": "Bearer " + f.read_text(encoding="utf-8").strip()}, "source": str(f)}
        f = d / "kaggle.json"
        if f.is_file():
            j = json.loads(f.read_text(encoding="utf-8"))
            if j.get("username") and j.get("key"):
                return {"auth": (j["username"], j["key"]), "source": str(f)}
    except (OSError, ValueError):
        pass
    return {}


def status() -> dict:
    c = credentials()
    return {"configured": bool(c), "source": c.get("source"), "url": base_url()}


def _client():
    import httpx
    c = credentials()
    if not c:
        raise KaggleError("No Kaggle sign-in found. Create an API token on kaggle.com (Settings -> API), then set the environment "
                          "variable KAGGLE_API_TOKEN (or KAGGLE_USERNAME and KAGGLE_KEY) and restart the app. Details: docs/KAGGLE.md")
    return httpx.Client(auth=c.get("auth"), headers=c.get("headers") or {}, follow_redirects=True,
                        timeout=httpx.Timeout(60.0, read=300.0))


def _explain(r, what: str) -> KaggleError:
    code = r.status_code
    if code in (401, 403):
        return KaggleError(f"Kaggle refused the request for {what} (HTTP {code}). Check the API token, and that you have accepted the "
                           "dataset's terms (or the competition rules) once on the Kaggle website while signed in.")
    if code == 404:
        return KaggleError(f"Kaggle has no {what}. Check the spelling, and that it is public or shared with you.")
    if code == 429:
        return KaggleError("Kaggle says too many requests. Wait a few minutes and try again.")
    return KaggleError(f"Kaggle answered HTTP {code} for {what}.")


def metadata(ref: dict) -> dict:
    """Title, size and licence of a dataset (nothing is downloaded). Competitions: only the name."""
    if ref["kind"] == "competition":
        return {"ref": ref["ref"], "title": ref["slug"], "kind": "competition", "size_bytes": None, "license": None, "url": f"https://www.kaggle.com/c/{ref['slug']}"}
    with _client() as c:
        r = c.get(f"{base_url()}/datasets/view/{ref['owner']}/{ref['slug']}")
    if r.status_code != 200:
        raise _explain(r, f"dataset '{ref['ref']}'")
    j = r.json()
    lics = j.get("licenses")
    lic = j.get("licenseName") or (lics[0].get("name") if isinstance(lics, list) and lics else None)
    return {"ref": ref["ref"], "title": j.get("title") or ref["slug"], "kind": "dataset", "subtitle": j.get("subtitle"),
            "size_bytes": j.get("totalBytes"), "license": lic, "last_updated": j.get("lastUpdated"),
            "url": f"https://www.kaggle.com/datasets/{ref['ref']}"}


def download(ref: dict, dest: Path, progress=None) -> Path:
    """Download the whole dataset as a ZIP into `dest` (a folder). A stopped download continues where it stopped."""
    dest.mkdir(parents=True, exist_ok=True)
    name = f"{ref['slug']}.zip"
    final, part = dest / name, dest / (name + ".part")
    if final.exists() and final.stat().st_size and __import__("zipfile").is_zipfile(final):
        return final
    if ref["kind"] == "competition":
        url = f"{base_url()}/competitions/data/download-all/{ref['slug']}"
    else:
        url = f"{base_url()}/datasets/download/{ref['owner']}/{ref['slug']}" + (f"?datasetVersionNumber={ref['version']}" if ref.get("version") else "")
    have = part.stat().st_size if part.exists() else 0
    with _client() as c:
        headers = {"Range": f"bytes={have}-"} if have else {}
        with c.stream("GET", url, headers=headers) as r:
            if r.status_code == 416 and have:                       # already complete
                part.replace(final)
                return final
            if r.status_code not in (200, 206):
                r.read()
                raise _explain(r, f"'{ref['ref']}'")
            total = int(r.headers.get("content-length") or 0)
            if r.status_code == 200:
                have = 0                                            # the server ignored the range: start again
            mode = "ab" if r.status_code == 206 else "wb"
            done = have
            with open(part, mode) as fh:
                for chunk in r.iter_bytes(1 << 20):
                    fh.write(chunk)
                    done += len(chunk)
                    if progress:
                        progress(done, have + total if total else 0)
    import zipfile
    if not zipfile.is_zipfile(part):
        head = part.read_bytes()[:200].decode("utf-8", "replace")
        part.unlink(missing_ok=True)
        raise KaggleError("Kaggle did not send a ZIP file (" + re.sub(r"\s+", " ", head)[:120] + "). Accept the dataset's terms on the website and try again.")
    part.replace(final)
    return final
