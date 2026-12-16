"""
Start the server:   python -m server            (settings in configs/server.json)
                    python -m server --port 8080 --no-browser
"""
import argparse
import threading
import time
import webbrowser

from .config import APP_NAME, get_server_settings


def main():
    cfg = get_server_settings()
    ap = argparse.ArgumentParser(description=f"Start the {APP_NAME} server")
    ap.add_argument("--host", default=cfg.host)
    ap.add_argument("--port", type=int, default=cfg.port)
    ap.add_argument("--no-browser", action="store_true", help="do not open the web browser")
    a = ap.parse_args()

    from aivd.compat import quiet_libraries
    quiet_libraries()
    import uvicorn

    from . import security
    if not security.has_users():
        print("[warning] No user exists yet. Create the first admin with:  python -m server.manage create-admin")
    url = f"http://{'localhost' if a.host in ('127.0.0.1', '0.0.0.0') else a.host}:{a.port}"
    print(f"\n  {APP_NAME}\n  App:      {url}/\n  API docs: {url}/docs\n  Stop:     Ctrl+C\n", flush=True)
    if cfg.open_browser and not a.no_browser:
        threading.Thread(target=lambda: (time.sleep(2.5), webbrowser.open(url)), daemon=True).start()
    workers = cfg.api_workers
    if workers > 1 and cfg.db_backend != "mongodb":
        print("[warning] scaling.api_workers > 1 needs the MongoDB database (TinyDB is a single file). Using 1 worker.")
        workers = 1
    if a.host not in ("127.0.0.1", "localhost", "::1"):
        print("[security] The server is reachable from the network. Put HTTPS in front of it (docs/DEPLOYMENT.md) and set AIVD_SECRET_KEY.")
    uvicorn.run("server.app:create_app", factory=True, host=a.host, port=a.port, log_level="warning",
                workers=workers if workers > 1 else None, proxy_headers=cfg.trust_proxy,
                forwarded_allow_ips="*" if cfg.trust_proxy else None)


if __name__ == "__main__":
    main()
