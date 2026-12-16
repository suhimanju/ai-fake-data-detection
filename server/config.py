"""Server settings (configs/server.json) and the folders the server uses."""
from __future__ import annotations

import os
from functools import lru_cache

from aivd.config import CONFIG_DIR, PROJECT_DIR, load_json

APP_NAME = "AI Fake Data Detection App - Team Phoenix"
API_PREFIX = "/api/v1"


class ServerSettings:
    def __init__(self, raw: dict):
        self.raw = raw
        self.host = os.environ.get("AIVD_HOST", raw.get("host", "127.0.0.1"))
        self.port = int(os.environ.get("AIVD_PORT", raw.get("port", 8000)))
        self.open_browser = bool(raw.get("open_browser", True))
        self.token_hours = float(raw.get("token_hours", 8))
        br = raw.get("branding", {})
        self.app_name = br.get("app_name", "AI Fake Data Detection")
        self.team = br.get("team", "Team Phoenix")
        self.logo = PROJECT_DIR / br.get("logo", "webui/branding/logo.svg")
        self.report_logo = PROJECT_DIR / br.get("report_logo", "webui/branding/logo.png")
        au = raw.get("auth", {})
        self.allow_registration = str(os.environ.get("AIVD_ALLOW_REGISTRATION", au.get("allow_registration", True))).lower() \
            in ("1", "true", "yes")
        self.registration_role = au.get("registration_role", "analyst")
        self.oidc = {name: cfg for name, cfg in (au.get("oidc") or {}).items()}
        for name, cfg in self.oidc.items():           # environment overrides, e.g. AIVD_GOOGLE_CLIENT_ID
            cfg["client_id"] = os.environ.get(f"AIVD_{name.upper()}_CLIENT_ID", cfg.get("client_id", ""))
            if os.environ.get(f"AIVD_{name.upper()}_ENABLED"):
                cfg["enabled"] = os.environ[f"AIVD_{name.upper()}_ENABLED"].lower() in ("1", "true", "yes")
        self.public_url = os.environ.get("AIVD_PUBLIC_URL", raw.get("public_url", "")).rstrip("/")
        up = raw.get("uploads", {})
        self.max_upload_gb = float(os.environ.get("AIVD_MAX_UPLOAD_GB", up.get("max_upload_gb", 20)))
        self.max_upload_mb = self.max_upload_gb * 1000
        self.chunk_mb = int(up.get("chunk_mb", 32))
        self.free_margin_gb = float(up.get("free_space_margin_gb", 2))
        db = raw.get("database", {})
        self.db_backend = os.environ.get("AIVD_DB_BACKEND", db.get("backend", "tinydb"))
        self.tinydb_file = PROJECT_DIR / os.environ.get("AIVD_TINYDB_FILE", db.get("tinydb_file", "server_data/aivd_db.json"))
        self.mongodb_url = os.environ.get("AIVD_MONGODB_URL", db.get("mongodb_url", "mongodb://localhost:27017"))
        self.mongodb_database = os.environ.get("AIVD_MONGODB_DATABASE", db.get("mongodb_database", "aivd"))
        st = raw.get("storage", {})
        s3 = st.get("s3", {})
        self.storage_backend = os.environ.get("AIVD_STORAGE_BACKEND", st.get("backend", "local"))
        self.s3_bucket = os.environ.get("AIVD_S3_BUCKET", s3.get("bucket", ""))
        self.s3_prefix = os.environ.get("AIVD_S3_PREFIX", s3.get("prefix", ""))
        self.s3_region = os.environ.get("AIVD_S3_REGION", s3.get("region", "")) or None
        self.s3_endpoint = os.environ.get("AIVD_S3_ENDPOINT_URL", s3.get("endpoint_url", "")) or None
        self.report_formats = list(raw.get("reports", {}).get("default_formats", ["pdf", "docx", "xlsx", "csv"]))
        self.max_attempts = int(raw.get("login_attempts_before_lockout", 5))
        self.lockout_minutes = float(raw.get("lockout_minutes", 5))
        self.cors_origins = list(raw.get("cors_origins", []))
        sec = raw.get("security", {})
        self.session_idle_minutes = float(os.environ.get("AIVD_SESSION_IDLE_MINUTES", sec.get("session_idle_minutes", 60)))
        self.max_sessions = int(sec.get("max_sessions_per_user", 10))
        self.min_password = int(os.environ.get("AIVD_MIN_PASSWORD", sec.get("min_password_length", 10)))
        self.login_rate = int(sec.get("login_rate_per_minute", 20))
        self.api_rate = int(sec.get("api_rate_per_minute", 900))
        # uploads (file parts, status, finish) have their own, larger allowance: one folder of 1,000 small files is
        # about 4,000 requests, and the browser already sends them a few at a time
        self.upload_rate = int(sec.get("upload_rate_per_minute", 30000))
        self.trust_proxy = str(os.environ.get("AIVD_TRUST_PROXY", sec.get("trust_proxy_headers", False))).lower() in ("1", "true", "yes")
        self.hsts = bool(sec.get("hsts", True))
        self.audit_days = int(sec.get("audit_retention_days", 365))
        sc = raw.get("scaling", {})
        cores = os.cpu_count() or 2

        def lane(env, key, auto):
            v = os.environ.get(env, sc.get(key, "auto"))
            return auto if str(v).lower() == "auto" else max(1, int(v))
        # "auto" sizes each lane from the CPU cores; AIVD_HEAVY_JOBS / heavy_jobs still work (= training_jobs)
        self.training_jobs = lane("AIVD_TRAINING_JOBS" if "AIVD_TRAINING_JOBS" in os.environ else "AIVD_HEAVY_JOBS",
                                  "training_jobs" if "training_jobs" in sc else "heavy_jobs", 2 if cores >= 16 else 1)
        self.heavy_jobs = self.training_jobs
        self.prediction_jobs = lane("AIVD_PREDICTION_JOBS", "prediction_jobs", max(1, min(3, cores // 4)))
        self.light_jobs = lane("AIVD_LIGHT_JOBS", "light_jobs", max(2, min(6, cores // 2)))
        self.api_workers = max(1, int(os.environ.get("AIVD_WORKERS", sc.get("api_workers", 1))))
        self.node = os.environ.get("AIVD_NODE_ID") or __import__("socket").gethostname()
        self.data_dir = PROJECT_DIR / os.environ.get("AIVD_DATA_DIR", raw.get("data_dir", "server_data"))
        self.users_file = self.data_dir / "users.json"
        self.secret_file = self.data_dir / "secret.key"
        self.jobs_dir = self.data_dir / "jobs"
        self.uploads_tmp = self.data_dir / "uploads_tmp"
        self.chunks_dir = self.data_dir / "chunked_uploads"
        self.workspace = PROJECT_DIR / "workspace"          # project files (local working copy)
        self.webui_dir = PROJECT_DIR / "webui"
        if self.tinydb_file.is_relative_to(PROJECT_DIR / "server_data") and self.data_dir != PROJECT_DIR / "server_data":
            self.tinydb_file = self.data_dir / self.tinydb_file.name     # test / alternate data dirs keep their own db
        for d in (self.data_dir, self.jobs_dir, self.uploads_tmp, self.chunks_dir, self.workspace):
            d.mkdir(parents=True, exist_ok=True)


@lru_cache(maxsize=1)
def get_server_settings() -> ServerSettings:
    return ServerSettings(load_json(CONFIG_DIR / "server.json"))
