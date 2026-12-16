"""
Regenerate docs/openapi.json and docs/postman_collection.json from the running code
(run it after you add or change an endpoint):

    python tools/make_api_docs.py
"""
import sys as _sys
from pathlib import Path as _Path
_sys.path.insert(0, str(_Path(__file__).resolve().parent.parent))  # project root

import json
import os
import tempfile
from pathlib import Path

os.environ.setdefault("AIVD_DATA_DIR", str(Path(tempfile.gettempdir()) / "aivd_docs_tmp"))

from server.app import create_app  # noqa: E402

DOCS = Path(__file__).resolve().parent.parent / "docs"


def example(schema, spec, depth=0):
    if depth > 4 or not schema:
        return None
    if "$ref" in schema:
        return example(spec["components"]["schemas"][schema["$ref"].split("/")[-1]], spec, depth + 1)
    if "examples" in schema and schema["examples"]:
        return schema["examples"][0]
    if "default" in schema:
        return schema["default"]
    if "anyOf" in schema:
        return example(next((s for s in schema["anyOf"] if s.get("type") != "null"), {}), spec, depth + 1)
    t = schema.get("type")
    if t == "object":
        return {k: example(v, spec, depth + 1) for k, v in schema.get("properties", {}).items()}
    if t == "array":
        return [example(schema.get("items", {}), spec, depth + 1)]
    if "enum" in schema:
        return schema["enum"][0]
    return {"string": "", "integer": 0, "number": 0, "boolean": False}.get(t)


def main():
    spec = create_app().openapi()
    DOCS.mkdir(exist_ok=True)
    (DOCS / "openapi.json").write_text(json.dumps(spec, indent=2), encoding="utf-8")
    folders = {}
    for path, methods in spec["paths"].items():
        for method, op in methods.items():
            tag = (op.get("tags") or ["Other"])[0]
            url_path = path.replace("/api/v1", "").replace("{", ":").replace("}", "")
            item = {"name": op.get("summary", path), "request": {
                "method": method.upper(), "header": [],
                "url": {"raw": "{{baseUrl}}" + url_path, "host": ["{{baseUrl}}"],
                        "path": [p for p in url_path.split("/") if p],
                        "variable": [{"key": p[1:], "value": ""} for p in url_path.split("/") if p.startswith(":")],
                        "query": [{"key": q["name"], "value": "", "disabled": not q.get("required")}
                                  for q in op.get("parameters", []) if q.get("in") == "query"]},
                "description": op.get("description", "")}}
            body = op.get("requestBody", {}).get("content", {})
            if "application/json" in body:
                ex = example(body["application/json"]["schema"], spec)
                item["request"]["header"].append({"key": "Content-Type", "value": "application/json"})
                item["request"]["body"] = {"mode": "raw", "raw": json.dumps(ex, indent=2),
                                           "options": {"raw": {"language": "json"}}}
            elif "multipart/form-data" in body:
                sch = body["multipart/form-data"]["schema"]
                if "$ref" in sch:
                    sch = spec["components"]["schemas"][sch["$ref"].split("/")[-1]]
                item["request"]["body"] = {"mode": "formdata", "formdata": [
                    {"key": k, "type": "file" if (v.get("format") == "binary" or v.get("type") == "array") else "text",
                     "value": "" if v.get("type") != "boolean" else "true"}
                    for k, v in sch.get("properties", {}).items()]}
            elif "application/octet-stream" in body:
                item["request"]["body"] = {"mode": "file", "file": {}}
            if path.endswith("/auth/login"):
                item["request"]["auth"] = {"type": "noauth"}
                item["request"]["body"]["raw"] = json.dumps({"username": "{{username}}", "password": "{{password}}"})
                item["event"] = [{"listen": "test", "script": {"type": "text/javascript", "exec": [
                    "const j = pm.response.json();",
                    "if (j.access_token) { pm.collectionVariables.set('token', j.access_token); }"]}}]
                item["name"] = "Log in (JSON) - run this first, it saves the token"
            folders.setdefault(tag, []).append(item)
    coll = {"info": {"name": spec["info"]["title"] + " API", "description": "Run 'Authentication > Log in' first. "
                     "Set username/password in the collection variables.",
                     "schema": "https://schema.getpostman.com/json/collection/v2.1.0/collection.json"},
            "auth": {"type": "bearer", "bearer": [{"key": "token", "value": "{{token}}", "type": "string"}]},
            "variable": [{"key": "baseUrl", "value": "http://localhost:8000/api/v1"},
                         {"key": "username", "value": "admin"}, {"key": "password", "value": ""},
                         {"key": "token", "value": ""}],
            "item": [{"name": t, "item": items} for t, items in folders.items()]}
    (DOCS / "postman_collection.json").write_text(json.dumps(coll, indent=2), encoding="utf-8")
    n = sum(len(v) for v in folders.values())
    print(f"[ok] docs/openapi.json ({len(spec['paths'])} paths) and docs/postman_collection.json ({n} requests)")


if __name__ == "__main__":
    main()
